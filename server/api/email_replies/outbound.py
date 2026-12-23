import base64
import logging
import re

import pypandoc

from api.messaging.models import Message
from api.utils.email_service import EmailService

from .models import EmailThreadConversation
from .threads import agent_address, reply_address

logger = logging.getLogger(__name__)

MAX_OUTBOUND_ATTACHMENT_BYTES = 30 * 1024 * 1024
_REPLY_PREFIX_RE = re.compile(r"^\s*(re|aw|rv|sv)\s*:", re.IGNORECASE)


def _reply_subject(subject: str) -> str:
    subject = (subject or "").strip()
    if _REPLY_PREFIX_RE.match(subject):
        return subject[:200]
    return f"Re: {subject}"[:200]


def markdown_to_email_html(text: str) -> str:
    body = pypandoc.convert_text(text, "html", format="gfm")
    return (
        '<div style="font-family: Arial, Helvetica, sans-serif; font-size: 14px; '
        f'line-height: 1.5; color: #1f2933;">{body}</div>'
    )


def _email_attachments(assistant: Message) -> list[dict]:
    from api.whatsapp.outbound_media import collect_assistant_file_attachments

    attachments: list[dict] = []
    total = 0
    for att in collect_assistant_file_attachments(assistant):
        with att.file.open("rb") as handle:
            raw = handle.read()
        total += len(raw)
        if not raw or total > MAX_OUTBOUND_ATTACHMENT_BYTES:
            logger.info(
                "email reply attachment not sent attachment_id=%s size=%s", att.id, len(raw)
            )
            continue
        meta = att.metadata or {}
        filename = meta.get("name") or meta.get("filename") or att.file.name.split("/")[-1]
        attachments.append(
            {"filename": filename[:200], "content": base64.b64encode(raw).decode("ascii")}
        )
    return attachments


def send_agent_email_reply(
    *,
    link: EmailThreadConversation,
    assistant: Message,
    inbound_subject: str,
    service: EmailService,
) -> dict:
    from api.ai_layers.tools.send_email import _agent_from_local_part
    from api.whatsapp.actions import _strip_attachment_manifest_for_whatsapp

    thread = link.thread
    agent = thread.agent
    local_part = _agent_from_local_part(agent.slug)
    address = reply_address(local_part, thread)

    text = _strip_attachment_manifest_for_whatsapp(assistant.text or "").strip()
    headers: dict[str, str] = {}
    if link.last_inbound_message_id:
        headers["In-Reply-To"] = link.last_inbound_message_id
        headers["References"] = link.references or link.last_inbound_message_id

    return service.send_email(
        to=[link.user.email],
        html=markdown_to_email_html(text),
        subject=_reply_subject(inbound_subject or thread.subject),
        from_email=agent_address(local_part),
        from_name=agent.name,
        attachments=_email_attachments(assistant) or None,
        reply_to=address,
        headers=headers or None,
    )
