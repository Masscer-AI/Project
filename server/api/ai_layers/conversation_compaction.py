"""Fold messages older than the live tail into one replaceable note."""

from __future__ import annotations

import logging
import time

from celery import shared_task
from django.core.cache import cache

from api.privacy.scope import bind_privacy_scope

logger = logging.getLogger(__name__)

TAIL_KEEP = 20
FILL_THRESHOLD = 0.80
NOTE_MAX_CHARS = 24_000
COMPACT_WAIT_SECONDS = 180
COMPACT_CACHE_SECONDS = 600
COMPACTION_MODEL = "gpt-6-luna"
POLL_SECONDS = 0.5

COMPACTION_INSTRUCTIONS = """You compact the older part of a chat so a later reply can continue without the original messages.

Write a record the assistant can rely on. Use the same language as the messages.
Include decisions, names, amounts, dates, open questions, and what the assistant already did.
Keep every attachment that appears: its id, its name, and why it mattered. Do not paste file contents.
Leave out greetings and questions that were restated without a new fact.
When a previous compaction note is included, fold it in. The new record replaces that note.
Stay concise. Do not invent facts that are not in the note or the messages.
"""


def compaction_cache_key(conversation_id: str) -> str:
    return f"conversation_compacting_{conversation_id}"


def is_compacting(conversation_id: str) -> bool:
    return cache.get(compaction_cache_key(str(conversation_id))) is not None


def _acquire(conversation_id: str) -> bool:
    return cache.add(
        compaction_cache_key(str(conversation_id)),
        time.time(),
        timeout=COMPACT_CACHE_SECONDS,
    )


def _release(conversation_id: str) -> None:
    cache.delete(compaction_cache_key(str(conversation_id)))


def messages_after_cursor(conversation) -> int:
    from api.messaging.models import Message

    qs = Message.objects.filter(conversation=conversation)
    cursor = conversation.compacted_through_message_id
    if cursor:
        qs = qs.filter(id__gt=cursor)
    return qs.count()


def select_tail(messages, keep: int = TAIL_KEEP):
    """Return (folded, tail). The tail grows by one when the cut splits a question from its answer."""
    rows = list(messages)
    if len(rows) <= keep:
        return [], rows
    cut = len(rows) - keep
    if (
        cut > 0
        and getattr(rows[cut], "type", None) == "assistant"
        and getattr(rows[cut - 1], "type", None) == "user"
    ):
        cut -= 1
    if cut <= 0:
        return [], rows
    return rows[:cut], rows[cut:]


def _message_row(message) -> dict:
    return {
        "id": message.id,
        "type": message.type,
        "text": message.text,
        "versions": message.versions or [],
        "attachments": message.attachments or [],
    }


def history_for_model(conversation, before_message_id, *, user_id=None) -> list[dict]:
    """Messages the model should see before the new user turn."""
    from api.ai_layers.tasks import _serialize_prev_messages
    from api.messaging.models import Message

    note = (conversation.compaction_note or "").strip()
    cursor = conversation.compacted_through_message_id
    if not note or not cursor:
        return _serialize_prev_messages(
            conversation,
            before_message_id,
            user_id=user_id,
        )

    tail = Message.objects.filter(
        conversation=conversation,
        id__gt=cursor,
        id__lt=before_message_id,
    ).order_by("id")
    preface = {
        "id": None,
        "type": "user",
        "text": f"Earlier in this conversation:\n{note}",
        "versions": [],
        "attachments": [],
    }
    return [preface, *[_message_row(message) for message in tail]]


def _render_folded_message(message) -> str:
    from api.ai_layers.tasks import _format_attachments_for_model_context

    role = "User" if message.type == "user" else "Assistant"
    text = message.text or ""
    attachments = _format_attachments_for_model_context(message.attachments or [])
    if attachments:
        text = f"{text}\n{attachments}".strip()
    return f"{role}: {text}"


def _folded_messages(conversation):
    from api.messaging.models import Message

    cursor = conversation.compacted_through_message_id
    qs = Message.objects.filter(conversation=conversation).order_by("id")
    if cursor:
        qs = qs.filter(id__gt=cursor)
    folded, _tail = select_tail(qs)
    return folded


def conversation_fill_ratio(
    conversation,
    *,
    user,
    agent_slugs: list[str],
    client_datetime: dict | None,
    multiagentic_modality: str,
) -> float | None:
    """Fill of the tightest context window for the payload the next turn would send."""
    if user is None or not agent_slugs:
        return None
    from api.ai_layers.composer_context import (
        _redact_turn,
        build_composer_turns,
        count_turn,
    )

    turns = build_composer_turns(
        conversation=conversation,
        user=user,
        agent_slugs=agent_slugs,
        draft_text="",
        pending_attachments=[],
        client_datetime=client_datetime,
        multiagentic_modality=multiagentic_modality,
    )
    sized = [turn for turn in turns if turn.context_window]
    if not sized:
        return None
    tightest = min(sized, key=lambda turn: turn.context_window)
    tokens = count_turn(_redact_turn(tightest, conversation.organization_id))
    return tokens / tightest.context_window


def _over_threshold(conversation, **kwargs) -> bool:
    if messages_after_cursor(conversation) <= TAIL_KEEP:
        return False
    ratio = conversation_fill_ratio(conversation, **kwargs)
    return ratio is not None and ratio >= FILL_THRESHOLD


def _emit(notify_route_id, conversation_id: str, event_type: str, **fields) -> None:
    if not notify_route_id:
        return
    from api.notify.actions import notify_user

    notify_user(
        notify_route_id,
        "agent_events_channel",
        {
            "type": event_type,
            "conversation_id": str(conversation_id),
            **fields,
        },
    )


def _wait(conversation_id: str, is_cancelled, timeout: float = COMPACT_WAIT_SECONDS) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if is_cancelled():
            return "cancelled"
        if not is_compacting(conversation_id):
            return "ready"
        time.sleep(POLL_SECONDS)
    return "timed_out"


def _usage_tokens(response) -> tuple[int, int]:
    usage = getattr(response, "usage", None)
    if usage is None:
        return 0, 0
    return (
        int(getattr(usage, "input_tokens", 0) or 0),
        int(getattr(usage, "output_tokens", 0) or 0),
    )


def _extract_output_text(response) -> str:
    output_text = getattr(response, "output_text", None)
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()
    chunks = []
    for item in getattr(response, "output", []) or []:
        if getattr(item, "type", "") != "message":
            continue
        for content in getattr(item, "content", []) or []:
            if getattr(content, "type", "") in ("output_text", "text"):
                text = getattr(content, "text", "")
                if text:
                    chunks.append(text)
    return "".join(chunks).strip()


def write_compaction(conversation, *, user_id=None) -> bool:
    """Replace the note with a summary of the previous note plus messages that fell out of the tail."""
    from api.messaging.models import Message

    conversation.refresh_from_db()
    folded = _folded_messages(conversation)
    if not folded:
        return False

    previous = (conversation.compaction_note or "").strip()
    sections = []
    if previous:
        sections.append(f"Previous compaction note:\n{previous}")
    rendered = "\n\n".join(_render_folded_message(message) for message in folded)
    sections.append(f"Messages to fold:\n{rendered}")
    prompt = "\n\n".join(sections)

    import os

    from openai import OpenAI

    from api.privacy.gate import responses_create
    from api.privacy.scope import using_privacy_organization

    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"), timeout=120)
    with using_privacy_organization(conversation.organization_id):
        response = responses_create(
            client,
            model=COMPACTION_MODEL,
            instructions=COMPACTION_INSTRUCTIONS,
            input=prompt,
            max_output_tokens=4000,
        )
    note = _extract_output_text(response)[:NOTE_MAX_CHARS].strip()
    if not note:
        raise RuntimeError("compaction model returned an empty note")

    if user_id:
        prompt_tokens, completion_tokens = _usage_tokens(response)
        if prompt_tokens or completion_tokens:
            try:
                from api.consumption.actions import register_llm_interaction

                register_llm_interaction(
                    user_id,
                    prompt_tokens,
                    completion_tokens,
                    COMPACTION_MODEL,
                    organization_id=conversation.organization_id,
                )
            except Exception:
                logger.exception(
                    "compaction usage registration failed conversation=%s",
                    conversation.id,
                )

    cursor = folded[-1].id
    conversation.compaction_note = note
    conversation.compacted_through_message_id = cursor
    conversation.save(
        update_fields=["compaction_note", "compacted_through_message_id", "updated_at"]
    )
    logger.info(
        "conversation compacted id=%s through=%s folded=%s note_chars=%s",
        conversation.id,
        cursor,
        len(folded),
        len(note),
    )
    return True


def ensure_before_turn(
    conversation,
    *,
    user,
    agent_slugs: list[str],
    notify_route_id,
    client_datetime: dict | None,
    multiagentic_modality: str,
    is_cancelled,
) -> str:
    """Wait for or run compaction before the agent loop. Returns ready, failed, or cancelled."""
    conversation.refresh_from_db()
    conversation_id = str(conversation.id)
    count_kwargs = {
        "user": user,
        "agent_slugs": agent_slugs,
        "client_datetime": client_datetime,
        "multiagentic_modality": multiagentic_modality,
    }

    def cancelled() -> bool:
        return bool(is_cancelled())

    if is_compacting(conversation_id):
        _emit(notify_route_id, conversation_id, "compacting", waiting=True)
        outcome = _wait(conversation_id, cancelled)
        if outcome == "cancelled":
            return "cancelled"
        if outcome == "timed_out":
            _emit(notify_route_id, conversation_id, "compaction_failed", waiting=True)
            return "failed"
        return "ready"

    if not _over_threshold(conversation, **count_kwargs):
        return "ready"

    if not _acquire(conversation_id):
        _emit(notify_route_id, conversation_id, "compacting", waiting=True)
        outcome = _wait(conversation_id, cancelled)
        if outcome == "cancelled":
            return "cancelled"
        if outcome == "timed_out":
            _emit(notify_route_id, conversation_id, "compaction_failed", waiting=True)
            return "failed"
        return "ready"

    _emit(notify_route_id, conversation_id, "compacting", waiting=True)
    try:
        write_compaction(conversation, user_id=getattr(user, "id", None))
    except Exception:
        logger.exception("inline compaction failed conversation=%s", conversation_id)
        _emit(notify_route_id, conversation_id, "compaction_failed", waiting=True)
        return "failed"
    finally:
        _release(conversation_id)
    return "ready"


def enqueue_after_turn(
    conversation,
    *,
    user,
    agent_slugs: list[str],
    notify_route_id,
    client_datetime: dict | None,
    multiagentic_modality: str,
    user_id=None,
) -> None:
    """Start a background compaction after a finished reply, when the thread is full."""
    conversation.refresh_from_db()
    conversation_id = str(conversation.id)
    if not _over_threshold(
        conversation,
        user=user,
        agent_slugs=agent_slugs,
        client_datetime=client_datetime,
        multiagentic_modality=multiagentic_modality,
    ):
        return
    if not _acquire(conversation_id):
        return
    _emit(notify_route_id, conversation_id, "compacting", waiting=False)
    try:
        compact_conversation_task.delay(
            conversation_id,
            notify_route_id,
            user_id,
        )
    except Exception:
        _release(conversation_id)
        logger.exception("failed to enqueue compaction conversation=%s", conversation_id)


@shared_task
@bind_privacy_scope
def compact_conversation_task(conversation_id: str, notify_route_id=None, user_id=None):
    from api.messaging.models import Conversation

    try:
        conversation = Conversation.objects.get(id=conversation_id)
        write_compaction(conversation, user_id=user_id)
        _emit(notify_route_id, conversation_id, "compacted", waiting=False)
    except Conversation.DoesNotExist:
        logger.warning("compaction skipped, conversation missing id=%s", conversation_id)
    except Exception:
        logger.exception("compaction task failed conversation=%s", conversation_id)
        _emit(notify_route_id, conversation_id, "compaction_failed", waiting=False)
    finally:
        _release(conversation_id)
