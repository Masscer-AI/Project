import logging

from celery import shared_task
from django.core.cache import cache

from api.utils.email_service import EmailService

logger = logging.getLogger(__name__)

PROCESSING_LOCK_SECONDS = 15 * 60


def _answer_by_email(prepared, email_id: str, service: EmailService) -> dict:
    from api.ai_layers.tasks import conversation_agent_task
    from api.messaging.models import Message
    from api.messaging.takeover import emit_message_created

    from .outbound import send_agent_email_reply

    link = prepared.link
    conversation = link.conversation
    thread = link.thread
    result = conversation_agent_task(
        conversation_id=str(conversation.id),
        user_inputs=prepared.user_inputs,
        tool_names=[],
        agent_slugs=[thread.agent.slug],
        user_id=prepared.user.id,
        user_message_metadata={
            "source": "email_reply",
            "email_inbound_id": email_id,
            "email_from": prepared.inbound.sender_email,
            "email_from_name": prepared.inbound.sender_name,
            "email_subject": prepared.inbound.subject,
            "email_thread_id": str(thread.id),
        },
    )

    if not isinstance(result, dict) or result.get("status") != "completed":
        logger.warning(
            "email reply agent run did not complete email_id=%s conversation=%s result=%r",
            email_id,
            conversation.id,
            result,
        )
        return {"status": "agent_incomplete", "email_id": email_id}

    assistant = Message.objects.filter(
        id=result.get("message_id"), conversation=conversation, type="assistant"
    ).first()
    if assistant is None:
        return {"status": "no_assistant_message", "email_id": email_id}

    emit_message_created([prepared.user.id], conversation, assistant)
    send_agent_email_reply(
        link=link,
        assistant=assistant,
        inbound_subject=prepared.inbound.subject,
        service=service,
    )
    return {"status": "sent", "email_id": email_id, "conversation_id": str(conversation.id)}


@shared_task
def process_inbound_email_reply(email_id: str):
    from .inbound import prepare_inbound_reply, processing_lock_key

    lock_key = processing_lock_key(email_id)
    if not cache.add(lock_key, True, PROCESSING_LOCK_SECONDS):
        return {"status": "skipped", "email_id": email_id}

    service = EmailService()
    try:
        prepared = prepare_inbound_reply(email_id, service)
        if prepared is None:
            return {"status": "skipped", "email_id": email_id}
        return _answer_by_email(prepared, email_id, service)
    finally:
        cache.delete(lock_key)
