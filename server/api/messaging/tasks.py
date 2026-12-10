import logging
from celery import shared_task
from .actions import generate_conversation_title
from .models import (
    Conversation,
    ScheduledConversationTask,
)
from .schedule_helpers import build_scheduled_task_execution_message
from api.authenticate.models import Organization
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

def _resolve_agent_slugs_for_scheduled_task(task: ScheduledConversationTask) -> list[str]:
    if task.agent_slugs:
        return [str(s) for s in task.agent_slugs if s]

    from api.ai_layers.models import Agent

    meta = task.conversation.metadata or {}
    related = meta.get("related_agents") or []
    agent_ids: list[int] = []
    for item in related:
        if isinstance(item, dict) and item.get("id") is not None:
            try:
                agent_ids.append(int(item["id"]))
            except (TypeError, ValueError):
                continue
    if not agent_ids:
        return []
    agents = Agent.objects.filter(id__in=agent_ids)
    by_id = {a.id: a.slug for a in agents}
    return [by_id[i] for i in agent_ids if i in by_id]

def enqueue_scheduled_conversation_task(task: ScheduledConversationTask) -> str | None:
    """Enqueue Celery ETA for a pending scheduled task; persist celery_task_id."""
    if task.status != ScheduledConversationTask.Status.PENDING or not task.next_run_at:
        return None
    async_result = run_scheduled_conversation_task.apply_async(
        args=[str(task.id)],
        eta=task.next_run_at,
    )
    task.celery_task_id = async_result.id
    task.save(update_fields=["celery_task_id", "updated_at"])
    return async_result.id

@shared_task
def async_generate_conversation_title(conversation_id: str):
    logger.info(
        "async_generate_conversation_title START conversation_id=%s",
        conversation_id,
    )
    try:
        title = generate_conversation_title(conversation_id=conversation_id)
        logger.info(
            "async_generate_conversation_title DONE conversation_id=%s result=%s",
            conversation_id,
            title,
        )
        return title
    except Exception:
        logger.exception(
            "async_generate_conversation_title FAILED conversation_id=%s",
            conversation_id,
        )
        raise

@shared_task
def widget_conversation_agent_task(
    *,
    conversation_id: str,
    user_inputs: list[dict],
    tool_names: list[str],
    agent_slug: str,
    widget_token: str,
    widget_session_id: str,
    regenerate_message_id: int | None = None,
    client_datetime: dict | None = None,
):
    """
    Dedicated widget agent task entrypoint.
    Keeps widget-specific validation/routing separate from generic conversation_agent_task.
    """
    from api.ai_layers.tasks import conversation_agent_task

    try:
        conversation = Conversation.objects.select_related(
            "chat_widget", "widget_visitor_session"
        ).get(id=conversation_id)
    except Conversation.DoesNotExist:
        return {"status": "error", "error": "Conversation not found"}

    if not conversation.chat_widget or conversation.chat_widget.token != widget_token:
        return {"status": "error", "error": "Conversation does not belong to widget"}
    if (
        not conversation.widget_visitor_session
        or str(conversation.widget_visitor_session_id) != str(widget_session_id)
    ):
        return {"status": "error", "error": "Conversation does not belong to widget session"}

    route_key = f"widget_session:{widget_session_id}"
    return conversation_agent_task(
        conversation_id=conversation_id,
        user_inputs=user_inputs,
        tool_names=tool_names,
        agent_slugs=[agent_slug],
        multiagentic_modality="isolated",
        user_id=route_key,
        regenerate_message_id=regenerate_message_id,
        client_datetime=client_datetime,
    )

def get_user_organization(user):
    """
    Obtiene la organización de un usuario (como owner o member).
    Retorna la primera organización encontrada.
    """
    if not user:
        return None
    
    owned_org = Organization.objects.filter(owner=user).first()
    if owned_org:
        return owned_org
    
    if hasattr(user, 'profile') and user.profile.organization:
        return user.profile.organization
    
    return None

@shared_task
def run_due_scheduled_conversation_tasks():
    """Beat catch-up: enqueue overdue pending scheduled conversation tasks."""
    now = timezone.now()
    due_ids = list(
        ScheduledConversationTask.objects.filter(
            status=ScheduledConversationTask.Status.PENDING,
            next_run_at__lte=now,
        ).values_list("id", flat=True)[:200]
    )
    for task_id in due_ids:
        run_scheduled_conversation_task.delay(str(task_id))
    if due_ids:
        logger.info(
            "run_due_scheduled_conversation_tasks enqueued %d overdue task(s)",
            len(due_ids),
        )
    return {"enqueued": len(due_ids)}

@shared_task
def run_scheduled_conversation_task(scheduled_task_id: str):
    """
    Claim a due ScheduledConversationTask and re-enter conversation_agent_task
    with the stored instruction as a user message.
    """
    from api.ai_layers.tasks import conversation_agent_task
    from api.messaging.schedule_helpers import (
        RECURRING_ADVANCE_EPSILON,
        compute_next_run_at,
    )
    from api.messaging.takeover import is_takeover_active

    from datetime import timedelta

    now = timezone.now()
    with transaction.atomic():
        try:
            task = (
                ScheduledConversationTask.objects.select_for_update()
                .select_related("conversation", "organization", "created_by")
                .get(id=scheduled_task_id)
            )
        except ScheduledConversationTask.DoesNotExist:
            logger.warning(
                "run_scheduled_conversation_task: task %s not found",
                scheduled_task_id,
            )
            return {"status": "error", "error": "not_found"}

        if task.status != ScheduledConversationTask.Status.PENDING:
            return {"status": "skipped", "reason": f"status_{task.status}"}
        if task.next_run_at and task.next_run_at > now:
            return {"status": "skipped", "reason": "not_due"}

        conversation = task.conversation
        if conversation is None or conversation.status == "deleted":
            task.status = ScheduledConversationTask.Status.CANCELLED
            task.last_error = "Conversation missing or deleted"
            task.save(update_fields=["status", "last_error", "updated_at"])
            return {"status": "skipped", "reason": "conversation_unavailable"}

        from api.whatsapp.conversations import resolve_scheduled_whatsapp_conversation

        resolved = resolve_scheduled_whatsapp_conversation(conversation)
        if resolved.id != conversation.id:
            task.conversation = resolved
            task.save(update_fields=["conversation", "updated_at"])
            conversation = resolved

        if is_takeover_active(conversation):
            task.next_run_at = now + timedelta(minutes=5)
            task.last_error = "Takeover active; deferred"
            task.save(update_fields=["next_run_at", "last_error", "updated_at"])
            logger.info(
                "run_scheduled_conversation_task deferred: takeover active task=%s",
                scheduled_task_id,
            )
            return {"status": "skipped", "reason": "takeover_active"}

        task.status = ScheduledConversationTask.Status.RUNNING
        task.save(update_fields=["status", "updated_at"])

    agent_slugs = _resolve_agent_slugs_for_scheduled_task(task)
    if not agent_slugs:
        task.status = ScheduledConversationTask.Status.FAILED
        task.last_error = "No agent_slugs available for scheduled run"
        task.last_run_at = now
        task.save(update_fields=["status", "last_error", "last_run_at", "updated_at"])
        return {"status": "error", "error": "no_agents"}

    execution_text = build_scheduled_task_execution_message(task)
    schedule_kind = (
        "recurring"
        if task.schedule_type == ScheduledConversationTask.ScheduleType.RECURRING
        else "one-off"
    )
    try:
        agent_run_result = conversation_agent_task(
            conversation_id=str(conversation.id),
            user_inputs=[{"type": "input_text", "text": execution_text}],
            tool_names=[],
            agent_slugs=agent_slugs,
            multiagentic_modality=task.multiagentic_modality or "isolated",
            user_id=task.created_by_id,
            user_message_metadata={
                "source": "scheduled_task",
                "scheduled_task_id": str(task.id),
                "scheduled_task_title": (task.title or "").strip() or None,
                "scheduled_task_kind": schedule_kind,
                "schedule_type": task.schedule_type,
                "scheduled_task_plan": (task.instruction_text or "").strip() or None,
            },
        )
    except Exception as exc:
        logger.exception(
            "run_scheduled_conversation_task agent failed task=%s",
            scheduled_task_id,
        )
        agent_run_result = {"status": "error", "error": str(exc)}

    run_finished_at = timezone.now()
    task.last_run_at = run_finished_at
    user_message_id = None
    if isinstance(agent_run_result, dict):
        user_message_id = agent_run_result.get("user_message_id")
    if user_message_id is not None:
        task.created_message_id = int(user_message_id)

    agent_status = agent_run_result.get("status") if isinstance(agent_run_result, dict) else None
    agent_ok = agent_status == "completed"
    if not agent_ok:
        err = ""
        if isinstance(agent_run_result, dict):
            err = str(agent_run_result.get("error") or agent_run_result.get("reason") or agent_status or "error")
        task.last_error = err[:2000]
        logger.error(
            "run_scheduled_conversation_task incomplete task=%s status=%s error=%s",
            scheduled_task_id,
            agent_status,
            task.last_error,
        )
    else:
        task.last_error = ""

    if task.schedule_type == ScheduledConversationTask.ScheduleType.ONCE:
        task.status = (
            ScheduledConversationTask.Status.DONE
            if agent_ok
            else ScheduledConversationTask.Status.FAILED
        )
        task.celery_task_id = None
        task.save(
            update_fields=[
                "status",
                "last_run_at",
                "last_error",
                "created_message_id",
                "celery_task_id",
                "updated_at",
            ]
        )
        return {"status": task.status, "agent_status": agent_status}

    try:
        next_run = compute_next_run_at(
            schedule_type="recurring",
            tz_name=task.timezone,
            cron=task.cron,
            after=run_finished_at + RECURRING_ADVANCE_EPSILON,
        )
        task.next_run_at = next_run
        task.status = ScheduledConversationTask.Status.PENDING
        task.save(
            update_fields=[
                "status",
                "next_run_at",
                "last_run_at",
                "last_error",
                "created_message_id",
                "updated_at",
            ]
        )
        enqueue_scheduled_conversation_task(task)
    except Exception as exc:
        logger.exception(
            "run_scheduled_conversation_task failed to advance recurrence task=%s",
            scheduled_task_id,
        )
        task.status = ScheduledConversationTask.Status.FAILED
        task.last_error = (task.last_error + f"; advance_failed: {exc}").strip("; ")[:2000]
        task.save(
            update_fields=[
                "status",
                "last_run_at",
                "last_error",
                "created_message_id",
                "updated_at",
            ]
        )
        return {"status": "failed", "error": "advance_failed"}

    return {
        "status": "completed" if agent_ok else "completed_with_error",
        "agent_status": agent_status,
        "next_run_at": task.next_run_at.isoformat() if task.next_run_at else None,
    }
