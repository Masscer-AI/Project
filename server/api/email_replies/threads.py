import re

from bs4 import BeautifulSoup
from django.conf import settings

from .models import EmailThread

_TOKEN_IN_ADDRESS_RE = re.compile(r"\+([a-f0-9]{24})@([a-z0-9.-]+)", re.IGNORECASE)


def _reply_domain() -> str:
    return (getattr(settings, "RESEND_FROM_DOMAIN", None) or "mail.masscer.ai").strip().lower()


def html_to_text(html: str) -> str:
    text = BeautifulSoup(html or "", "html.parser").get_text("\n")
    lines = [line.strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def agent_address(local_part: str) -> str:
    return f"{local_part}@{_reply_domain()}"


def reply_address(local_part: str, thread: EmailThread) -> str:
    return f"{local_part}+{thread.token}@{_reply_domain()}"


def create_email_thread(
    *,
    organization,
    agent,
    created_by_id: int | None,
    source_conversation_id: str | None,
    subject: str,
    html: str,
    recipient_user_ids: list[int],
) -> EmailThread:
    from api.messaging.models import Conversation

    source_id = None
    if source_conversation_id and Conversation.objects.filter(pk=source_conversation_id).exists():
        source_id = source_conversation_id

    return EmailThread.objects.create(
        organization=organization,
        agent=agent,
        created_by_id=created_by_id,
        source_conversation_id=source_id,
        subject=subject[:255],
        body_text=html_to_text(html)[:20000],
        recipient_user_ids=sorted(set(recipient_user_ids)),
    )


def find_thread_for_addresses(addresses: list[str]) -> EmailThread | None:
    domain = _reply_domain()
    for address in addresses:
        match = _TOKEN_IN_ADDRESS_RE.search(address or "")
        if not match or match.group(2).lower() != domain:
            continue
        thread = (
            EmailThread.objects.select_related("agent", "organization")
            .filter(token=match.group(1).lower())
            .first()
        )
        if thread:
            return thread
    return None
