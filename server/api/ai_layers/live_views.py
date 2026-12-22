import json
import secrets

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from api.ai_layers.access import accessible_agents_qs, get_user_organization
from api.ai_layers.agent_task_helpers import validate_conversation_access
from api.ai_layers.live_voice import (
    MAX_SESSION_SECONDS,
    billing_organization_id,
    live_options,
    save_spoken_messages,
    session_context,
    spoken_messages,
)
from api.ai_layers.models import AgentKind, LanguageModel
from api.authenticate.decorators.feature_flag_required import feature_flag_required
from api.authenticate.decorators.token_required import token_required
from api.consumption.actions import (
    LIVE_MODEL_PRICING_USD_PER_MINUTE,
    _check_org_subscription,
    register_live_session,
    register_llm_interaction,
)
from api.messaging.models import Conversation


def _from_streaming_server(request) -> bool:
    expected = settings.INTERNAL_MCP_INTROSPECT_TOKEN
    sent = request.headers.get("Authorization", "")
    return bool(expected) and secrets.compare_digest(sent, f"Bearer {expected}")


def _body(request) -> dict | None:
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _conversation(conversation_id) -> Conversation | None:
    try:
        return Conversation.objects.filter(id=conversation_id).first()
    except ValidationError:
        return None


def _whole_number(value) -> bool:
    return type(value) is int and value >= 0


def _session_target(request):
    payload = _body(request)
    if payload is None:
        return None, None, None, JsonResponse({"error": "Invalid JSON body"}, status=400)
    conversation = _conversation(payload.get("conversation_id"))
    if conversation is None:
        return None, None, None, JsonResponse(
            {"error": "Conversation not found"}, status=404
        )
    denied = validate_conversation_access(
        conversation, request.user, get_user_organization(request.user)
    )
    if denied:
        return None, None, None, denied
    agent = (
        accessible_agents_qs(request.user)
        .filter(
            slug=payload.get("agent_slug"),
            agent_kind=AgentKind.CONVERSATIONAL_AGENT,
        )
        .first()
    )
    if agent is None:
        return None, None, None, JsonResponse({"error": "Agent not found"}, status=404)
    return payload, conversation, agent, None


@csrf_exempt
@require_POST
@token_required
@feature_flag_required("live-voice-chat")
def live_session(request):
    _payload, conversation, agent, refused = _session_target(request)
    if refused:
        return refused
    organization_id = billing_organization_id(conversation)
    if organization_id is not None:
        allowed, reason = _check_org_subscription(organization_id)
        if not allowed:
            return JsonResponse(
                {"error": "organization_billing_blocked", "billing_reason": reason},
                status=402,
            )
    return JsonResponse(session_context(request.user, conversation, agent))


@csrf_exempt
@require_POST
@token_required
@feature_flag_required("live-voice-chat")
def live_messages(request):
    payload, conversation, agent, refused = _session_target(request)
    if refused:
        return refused
    messages = spoken_messages(payload.get("messages"))
    if messages is None:
        return JsonResponse({"error": "Invalid messages"}, status=400)
    return JsonResponse(
        {"message_ids": save_spoken_messages(conversation, agent, messages)}
    )


@require_GET
@token_required
def live_voice_options(request):
    return JsonResponse(live_options())


@csrf_exempt
@require_POST
def live_usage(request):
    if not _from_streaming_server(request):
        return JsonResponse({"error": "Not allowed"}, status=401)
    payload = _body(request)
    if payload is None:
        return JsonResponse({"error": "Invalid JSON body"}, status=400)
    seconds = payload.get("seconds")
    tokens = [payload.get("input_tokens"), payload.get("output_tokens")]
    if (
        type(seconds) not in (int, float)
        or not 0 <= seconds <= MAX_SESSION_SECONDS * 2
        or payload.get("live_model") not in LIVE_MODEL_PRICING_USD_PER_MINUTE
        or not all(_whole_number(count) for count in [*tokens, payload.get("user_id")])
        or not LanguageModel.objects.filter(
            slug=payload.get("delegate_model")
        ).exists()
    ):
        return JsonResponse({"error": "Invalid usage"}, status=400)
    user = User.objects.filter(id=payload.get("user_id")).first()
    conversation = _conversation(payload.get("conversation_id"))
    if user is None or conversation is None:
        return JsonResponse({"error": "Session not found"}, status=404)
    organization_id = billing_organization_id(conversation)
    billed = register_live_session(
        user.id, payload["live_model"], seconds, organization_id=organization_id
    )
    if any(tokens):
        register_llm_interaction(
            user.id,
            tokens[0],
            tokens[1],
            payload["delegate_model"],
            organization_id=organization_id,
        )
    return JsonResponse({"billed": billed})
