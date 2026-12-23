import logging
import mimetypes
import re
import uuid
from dataclasses import dataclass, field
from email.utils import parseaddr

import requests
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.db import transaction

from api.authenticate.org_membership import user_belongs_to_organization
from api.messaging.models import Conversation, Message, MessageAttachment
from api.utils.email_service import EmailService

from .models import EmailThread, EmailThreadConversation
from .threads import find_thread_for_addresses, html_to_text

logger = logging.getLogger(__name__)

MAX_REPLY_TEXT_CHARS = 20000
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
MAX_ATTACHMENTS = 10
MIN_INLINE_IMAGE_BYTES = 15 * 1024
INLINE_IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/webp", "image/gif"})

_QUOTE_HEADER_RE = re.compile(
    r"^\s*(On|El|Le|Am)\s.{0,300}?(wrote|escribió|a écrit|schrieb)\s*:\s*$",
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)
_ORIGINAL_MESSAGE_RE = re.compile(
    r"^\s*(-{2,}\s*(Original Message|Mensaje original)\s*-{2,}|_{10,})\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_OUTLOOK_HEADER_RE = re.compile(r"^\s*(From|De)\s*:\s.+$", re.IGNORECASE | re.MULTILINE)


@dataclass
class InboundEmail:
    email_id: str
    sender_email: str
    sender_name: str
    subject: str
    text: str
    message_id: str
    references: str
    addresses: list[str]
    authenticated: bool
    attachments: list[dict] = field(default_factory=list)


def _header(headers: dict, name: str) -> str:
    for key, value in (headers or {}).items():
        if key.lower() == name.lower():
            return value if isinstance(value, str) else ""
    return ""


def _is_authenticated(authentication: dict | None) -> bool:
    if not isinstance(authentication, dict):
        return False
    return any(authentication.get(check) == "pass" for check in ("dmarc", "dkim", "spf"))


def strip_quoted_reply(text: str) -> str:
    cut = len(text)
    for pattern in (_QUOTE_HEADER_RE, _ORIGINAL_MESSAGE_RE, _OUTLOOK_HEADER_RE):
        match = pattern.search(text)
        if match:
            cut = min(cut, match.start())
    kept = [line for line in text[:cut].splitlines() if not line.lstrip().startswith(">")]
    return "\n".join(kept).strip()


def _parse_received_email(email_id: str, data: dict) -> InboundEmail:
    headers = data.get("headers") or {}
    sender_name, sender_email = parseaddr(_header(headers, "from") or data.get("from") or "")
    if not sender_email:
        sender_email = data.get("from") or ""

    body = data.get("text") or html_to_text(data.get("html") or "")
    addresses = [
        *(data.get("to") or []),
        *(data.get("cc") or []),
        *(data.get("received_for") or []),
    ]
    message_id = data.get("message_id") or _header(headers, "message-id")
    references = " ".join(
        part for part in (_header(headers, "references"), message_id) if part
    ).strip()

    return InboundEmail(
        email_id=email_id,
        sender_email=sender_email.strip().lower(),
        sender_name=sender_name.strip(),
        subject=(data.get("subject") or "").strip(),
        text=strip_quoted_reply(body)[:MAX_REPLY_TEXT_CHARS],
        message_id=message_id,
        references=references,
        addresses=[a for a in addresses if isinstance(a, str)],
        authenticated=_is_authenticated(data.get("authentication")),
        attachments=list(data.get("attachments") or []),
    )


def fetch_inbound_email(email_id: str, service: EmailService) -> InboundEmail:
    return _parse_received_email(email_id, service.get_received_email(email_id))


def _sender_user(thread: EmailThread, sender_email: str) -> User | None:
    allowed_ids = set(thread.recipient_user_ids or [])
    allowed_ids.update(thread.conversations.values_list("user_id", flat=True))
    user = (
        User.objects.filter(id__in=allowed_ids, email__iexact=sender_email)
        .order_by("id")
        .first()
    )
    if user is None or not user_belongs_to_organization(user, thread.organization):
        return None
    return user


def _thread_conversation(thread: EmailThread, user: User) -> EmailThreadConversation:
    from api.messaging.schemas import metadata_payload_for_related_agents

    with transaction.atomic():
        link = (
            EmailThreadConversation.objects.select_for_update()
            .select_related("conversation")
            .filter(thread=thread, user=user)
            .first()
        )
        if link:
            return link

        conversation = Conversation.objects.create(
            user=user,
            organization=thread.organization,
            title=thread.subject[:255],
            metadata=metadata_payload_for_related_agents([thread.agent_id]),
        )
        if thread.body_text:
            Message.objects.create(
                conversation=conversation,
                type="assistant",
                text=thread.body_text,
                metadata={"source": "email_outbound", "email_thread_id": str(thread.id)},
            )
        return EmailThreadConversation.objects.create(
            thread=thread, user=user, conversation=conversation
        )


def _content_type(item: dict) -> str:
    return (item.get("content_type") or "").split(";")[0].strip().lower()


def _is_inline(item: dict) -> bool:
    return (item.get("content_disposition") or "").lower() == "inline"


def _may_be_wanted(item: dict) -> bool:
    return not _is_inline(item) or _content_type(item) in INLINE_IMAGE_TYPES


def _attachment_filename(item: dict) -> str:
    filename = (item.get("filename") or "").strip()
    if filename:
        return filename[:200]
    extension = mimetypes.guess_extension(_content_type(item)) or ""
    return f"{'inline-image' if _is_inline(item) else 'attachment'}{extension}"


def _store_attachments(
    inbound: InboundEmail,
    conversation: Conversation,
    user: User,
    service: EmailService,
) -> list[str]:
    if not any(_may_be_wanted(a) for a in inbound.attachments):
        return []

    stored: list[str] = []
    for item in service.list_received_email_attachments(inbound.email_id):
        if not _may_be_wanted(item):
            continue
        if len(stored) >= MAX_ATTACHMENTS:
            break
        size = item.get("size") or 0
        url = item.get("download_url")
        too_small_inline = _is_inline(item) and size and size < MIN_INLINE_IMAGE_BYTES
        if not url or size > MAX_ATTACHMENT_BYTES or too_small_inline:
            logger.info(
                "email reply attachment skipped email_id=%s filename=%s size=%s",
                inbound.email_id,
                item.get("filename"),
                size,
            )
            continue
        response = requests.get(url, timeout=60)
        response.raise_for_status()
        content = response.content
        if len(content) > MAX_ATTACHMENT_BYTES:
            continue
        if _is_inline(item) and len(content) < MIN_INLINE_IMAGE_BYTES:
            continue
        filename = _attachment_filename(item)
        attachment = MessageAttachment.objects.create(
            conversation=conversation,
            user=user,
            kind="file",
            content_type=_content_type(item) or "application/octet-stream",
            file=ContentFile(content, name=f"email-{uuid.uuid4().hex[:8]}-{filename}"),
            metadata={"name": filename, "source": "email_reply"},
        )
        stored.append(str(attachment.id))
    return stored


def processing_lock_key(email_id: str) -> str:
    return f"email_replies:processing:{email_id}"


def _already_processed(email_id: str) -> bool:
    return Message.objects.filter(
        type="user", metadata__email_inbound_id=email_id
    ).exists()


@dataclass
class PreparedReply:
    link: EmailThreadConversation
    user: User
    user_inputs: list[dict]
    inbound: InboundEmail


def prepare_inbound_reply(email_id: str, service: EmailService) -> PreparedReply | None:
    if _already_processed(email_id):
        return None

    inbound = fetch_inbound_email(email_id, service)
    thread = find_thread_for_addresses(inbound.addresses)
    if thread is None:
        logger.info("email reply ignored: no thread email_id=%s", email_id)
        return None
    if not inbound.authenticated:
        logger.warning(
            "email reply ignored: sender not authenticated email_id=%s thread=%s",
            email_id,
            thread.id,
        )
        return None
    user = _sender_user(thread, inbound.sender_email)
    if user is None:
        logger.warning(
            "email reply ignored: sender is not a recipient email_id=%s thread=%s",
            email_id,
            thread.id,
        )
        return None

    link = _thread_conversation(thread, user)
    attachment_ids = _store_attachments(inbound, link.conversation, user, service)
    if not inbound.text and not attachment_ids:
        logger.info("email reply ignored: empty body email_id=%s", email_id)
        return None

    text = inbound.text or "See the attached file(s)."
    user_inputs: list[dict] = [{"type": "input_text", "text": text}]
    user_inputs.extend(
        {"type": "input_attachment", "attachment_id": att_id} for att_id in attachment_ids
    )

    link.last_inbound_message_id = inbound.message_id[:998]
    link.references = inbound.references[-4000:]
    link.save(update_fields=["last_inbound_message_id", "references"])

    return PreparedReply(link=link, user=user, user_inputs=user_inputs, inbound=inbound)
