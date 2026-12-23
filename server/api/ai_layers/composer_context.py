"""First-call context size for the chat composer.

Counts the input the next send will hand the model (instructions, tool
schemas, recent history, and the draft), then compares it with that model's
context window. Tool results from the turn itself are not included.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from api.authenticate.decorators.token_required import token_required

logger = logging.getLogger(__name__)

MAX_AGENTS = 6
MAX_DRAFT_CHARS = 200_000
MAX_PENDING_ATTACHMENTS = 20


@dataclass
class ComposerTurn:
    agent_slug: str
    agent_name: str
    model_slug: str
    model_name: str
    provider: str
    context_window: int | None
    instructions: str
    inputs: list[dict]
    tools: list[dict] = field(default_factory=list)


def _append_unique(names: list[str], tool: str) -> None:
    if tool not in names:
        names.append(tool)


def effective_web_chat_tool_names(
    agent,
    *,
    actor_user_id: int | None,
    organization,
    is_widget_chat: bool,
    is_whatsapp_chat: bool,
    has_alert_rules: bool,
) -> list[str]:
    """Tool names a web chat turn will register, including the usual auto-injects."""
    from api.ai_layers.tools import (
        CHAT_REQUIRED_TOOL_NAMES,
        SCHEDULE_AGENT_TOOL_NAMES,
        WHATSAPP_TEMPLATE_AGENT_TOOL_NAMES,
        WIDGET_UNAVAILABLE_TOOL_NAMES,
        canonical_tool_name,
    )
    from api.ai_layers.tools.calendar_tool_helpers import CALENDAR_AGENT_TOOL_NAMES
    from api.document_templates.context import agent_has_template_assignments
    from api.integrations.services import user_has_personal_google_calendar
    from api.whatsapp.models import WSNumber

    is_embedded = is_widget_chat or is_whatsapp_chat
    names: list[str] = []
    for raw in agent.pre_approved_tools or []:
        if isinstance(raw, str) and raw.strip():
            _append_unique(names, canonical_tool_name(raw.strip()))

    if not is_embedded and actor_user_id is not None:
        for required in CHAT_REQUIRED_TOOL_NAMES:
            _append_unique(names, required)

    has_calendar = (
        actor_user_id is not None
        and user_has_personal_google_calendar(actor_user_id)
    )
    if not has_calendar:
        names = [name for name in names if name not in CALENDAR_AGENT_TOOL_NAMES]
    elif not is_embedded:
        for calendar_tool in CALENDAR_AGENT_TOOL_NAMES:
            _append_unique(names, calendar_tool)

    line_qs = WSNumber.objects.filter(agent_id=agent.id).exclude(
        platform_id__isnull=True
    ).exclude(platform_id="")
    if organization is not None:
        line_qs = line_qs.filter(organization=organization)
    if not line_qs.exists():
        names = [
            name for name in names if name not in WHATSAPP_TEMPLATE_AGENT_TOOL_NAMES
        ]

    if is_widget_chat:
        names = [name for name in names if name not in WIDGET_UNAVAILABLE_TOOL_NAMES]
    if is_whatsapp_chat:
        names = [
            name
            for name in names
            if name not in ("list_agents", "handoff_to_agent")
        ]

    if has_alert_rules and not is_whatsapp_chat:
        _append_unique(names, "raise_alert")
    else:
        names = [name for name in names if name != "raise_alert"]

    if not is_embedded:
        _append_unique(names, "read_plugin_instructions")

    if organization is not None and not is_embedded:
        for tagging_tool in (
            "query_organization_tags",
            "create_organization_tag",
            "change_conversation_tags",
            "get_tag_context",
            "query_conversation",
            "list_conversations",
            "change_conversation_summary",
        ):
            if actor_user_id is not None or tagging_tool in (
                "query_organization_tags",
                "create_organization_tag",
                "change_conversation_tags",
            ):
                _append_unique(names, tagging_tool)

    if agent_has_template_assignments(agent):
        _append_unique(names, "list_document_templates")
        _append_unique(names, "render_document_template")

    for file_tool in (
        "generate_document_file",
        "generate_excel_file",
        "generate_text_file",
    ):
        _append_unique(names, file_tool)

    if (
        not is_embedded
        and actor_user_id is not None
        and organization is not None
    ):
        from django.contrib.auth.models import User

        actor = User.objects.filter(pk=actor_user_id).only("email").first()
        if actor is not None and (actor.email or "").strip():
            for email_tool in (
                "send_email",
                "list_organization_members",
                "list_organization_roles",
            ):
                _append_unique(names, email_tool)
        if line_qs.exists():
            for whatsapp_tool in WHATSAPP_TEMPLATE_AGENT_TOOL_NAMES:
                _append_unique(names, whatsapp_tool)
        for schedule_tool in SCHEDULE_AGENT_TOOL_NAMES:
            _append_unique(names, schedule_tool)

    return names


def _organization_for(conversation, agent):
    organization = getattr(conversation, "organization", None) or getattr(
        agent, "organization", None
    )
    if organization is not None:
        return organization
    if getattr(conversation, "user", None):
        from api.messaging.tasks import get_user_organization

        return get_user_organization(conversation.user)
    return None


def _alert_rules(conversation, agent, organization):
    if organization is None or conversation.ws_number_id:
        return []
    from api.messaging.models import ConversationAlertRule

    rules = []
    rules_qs = ConversationAlertRule.objects.filter(
        organization=organization,
        enabled=True,
    ).prefetch_related("agents")
    for rule in rules_qs:
        if rule.scope == "all_conversations":
            rules.append(rule)
        elif rule.scope == "selected_agents" and agent in rule.agents.all():
            rules.append(rule)
    return rules


def _instructions_for(
    *,
    agent,
    conversation,
    organization,
    actor_user_id,
    tool_names: list[str],
    alert_rules,
    client_datetime,
    is_whatsapp_chat: bool,
) -> str:
    from api.ai_layers.tasks import (
        CHAT_MARKDOWN_RULES,
        GENERAL_RULES,
        WHATSAPP_TEXT_RULES,
        _agent_clock_context,
        _conversation_summary_instruction_block,
        _conversation_tags_instruction_block,
    )
    from api.ai_layers.plugins import format_available_plugins_summary
    from api.document_templates.context import (
        agent_has_template_assignments,
        format_assigned_templates_instruction,
    )
    from api.finetuning.context_injection import (
        format_completions_context_block,
        get_completions_for_context,
    )

    text = agent.format_prompt()
    text += f"\n\nYour name is: {agent.name}."
    text += f"\n{_agent_clock_context(client_datetime, organization_id=getattr(organization, 'id', None))}"

    if actor_user_id:
        from api.authenticate.models import UserProfile

        profile = UserProfile.objects.filter(user_id=actor_user_id).first()
        if profile is not None:
            profile_text = profile.get_as_text()
            if profile_text:
                text += f"\n{profile_text}"

    training = format_completions_context_block(
        get_completions_for_context(agent, conversation)
    )
    if training:
        text += training

    if alert_rules:
        rules_info = [
            {"id": str(rule.id), "name": rule.name, "trigger": rule.trigger}
            for rule in alert_rules
        ]
        existing = list(
            conversation.alerts.values(
                "id", "alert_rule_id", "status", "reasoning", "extractions", "title"
            )
        )
        text += (
            "\n\n=== ALERT RULES ===\n"
            f"RULES:\n{json.dumps(rules_info, ensure_ascii=False)}\n\n"
            f"ALREADY RAISED:\n{json.dumps(existing, ensure_ascii=False, default=str)}\n"
            "=== END ALERT RULES ===\n"
        )

    if organization is not None and not is_whatsapp_chat and conversation.chat_widget_id is None:
        text += (
            "\n\n=== CONVERSATION SUMMARY ===\n"
            f"{_conversation_summary_instruction_block(conversation)}"
            "=== END CONVERSATION SUMMARY ===\n"
        )
        text += (
            "\n\n=== CONVERSATION TAGS ===\n"
            f"{_conversation_tags_instruction_block(conversation, organization.id)}"
            "=== END CONVERSATION TAGS ===\n"
        )
        text += format_available_plugins_summary()

    if agent_has_template_assignments(agent):
        text += format_assigned_templates_instruction(agent)

    text += GENERAL_RULES
    text += WHATSAPP_TEXT_RULES if is_whatsapp_chat else CHAT_MARKDOWN_RULES
    if tool_names:
        text += "\n\nEnabled tools: " + ", ".join(tool_names) + "."
    return text


def _openai_tool_definitions(agent_tools: list[dict]) -> list[dict]:
    from api.ai_layers.agent_loop import (
        _add_additional_properties_false,
        _is_pydantic_class,
    )

    definitions = []
    for tool in agent_tools:
        parameters = tool["parameters"]
        if _is_pydantic_class(parameters):
            schema = parameters.model_json_schema()
        elif isinstance(parameters, dict):
            schema = dict(parameters)
        else:
            continue
        _add_additional_properties_false(schema)
        definitions.append(
            {
                "type": "function",
                "name": tool["name"],
                "description": tool["description"],
                "parameters": schema,
                "strict": True,
            }
        )
    return definitions


def _redact_turn(turn: ComposerTurn, organization_id) -> ComposerTurn:
    from api.privacy.gate import Gate
    from api.privacy.scope import anonymization_enabled, using_privacy_organization

    with using_privacy_organization(organization_id):
        if not anonymization_enabled():
            return turn
        gate = Gate()
        return ComposerTurn(
            agent_slug=turn.agent_slug,
            agent_name=turn.agent_name,
            model_slug=turn.model_slug,
            model_name=turn.model_name,
            provider=turn.provider,
            context_window=turn.context_window,
            instructions=gate.redact(turn.instructions),
            inputs=gate.redact(turn.inputs),
            tools=turn.tools,
        )


def count_turn(turn: ComposerTurn) -> int:
    if turn.provider == "google":
        return _count_google(turn)
    return _count_openai(turn)


def _count_openai(turn: ComposerTurn) -> int:
    import os

    from openai import OpenAI

    client = OpenAI(
        api_key=os.environ.get("OPENAI_API_KEY"),
        timeout=20,
    )
    payload = turn.inputs or " "
    response = client.responses.input_tokens.count(
        model=turn.model_slug,
        instructions=turn.instructions,
        input=payload,
        tools=turn.tools or None,
    )
    return int(response.input_tokens)


def _count_google(turn: ComposerTurn) -> int:
    from google.genai import types as genai_types

    from api.utils.vertex_gemini_text import (
        VertexGeminiText,
        _openai_style_messages_to_contents,
    )

    messages = [item for item in turn.inputs if (item.get("content") or "").strip()]
    if not messages:
        messages = [{"role": "user", "content": " "}]
    vx = VertexGeminiText()
    try:
        contents = _openai_style_messages_to_contents(
            messages, genai_types=genai_types
        )
        gemini_tools = None
        if turn.tools:
            declarations = [
                genai_types.FunctionDeclaration(
                    name=tool["name"],
                    description=tool["description"],
                    parameters_json_schema=tool["parameters"],
                )
                for tool in turn.tools
            ]
            gemini_tools = [genai_types.Tool(function_declarations=declarations)]
        config = genai_types.CountTokensConfig(
            system_instruction=turn.instructions or None,
            tools=gemini_tools,
        )
        response = vx._get_client().models.count_tokens(
            model=turn.model_slug,
            contents=contents,
            config=config,
        )
    finally:
        vx.close()
    return int(response.total_tokens)


def _percent(tokens: int, window: int | None) -> float | None:
    if not window:
        return None
    return round(tokens * 1000 / window) / 10


def _segments(turn: ComposerTurn, total: int) -> dict[str, int]:
    """Split the counted total across instructions, tools, and the thread."""
    weights = {
        "instructions": len(turn.instructions or ""),
        "tools": len(json.dumps(turn.tools, ensure_ascii=False)) if turn.tools else 0,
        "conversation": sum(
            len(str(item.get("content") or "")) for item in turn.inputs
        ),
    }
    weight_sum = sum(weights.values()) or 1
    allocated = {
        key: total * weight // weight_sum for key, weight in weights.items()
    }
    leftover = total - sum(allocated.values())
    largest = max(weights, key=weights.get)
    allocated[largest] += leftover
    return allocated


def build_composer_turns(
    *,
    conversation,
    user,
    agent_slugs: list[str],
    draft_text: str,
    pending_attachments: list[dict],
    client_datetime: dict | None,
    multiagentic_modality: str,
) -> list[ComposerTurn]:
    from api.ai_layers.access import accessible_agents_qs
    from api.ai_layers.conversation_compaction import history_for_model
    from api.ai_layers.tasks import (
        _agent_loop_provider_from_llm,
        _build_agent_loop_inputs,
    )
    from api.ai_layers.tools import resolve_tools
    from api.messaging.models import Message

    last_id = (
        Message.objects.filter(conversation=conversation)
        .order_by("-id")
        .values_list("id", flat=True)
        .first()
    )
    history = history_for_model(
        conversation,
        (last_id or 0) + 1,
        user_id=user.id,
    )
    draft = draft_text if draft_text.strip() else ""
    attachment_rows = []
    for item in pending_attachments:
        attachment_rows.append(
            {
                "type": item.get("type") or "attachment",
                "name": item.get("name") or "",
            }
        )

    agents = {
        agent.slug: agent
        for agent in accessible_agents_qs(user)
        .filter(slug__in=agent_slugs)
        .select_related("llm", "llm__provider", "organization")
    }
    ordered = [agents[slug] for slug in agent_slugs if slug in agents]
    turns: list[ComposerTurn] = []
    for agent in ordered:
        organization = _organization_for(conversation, agent)
        is_widget = conversation.chat_widget_id is not None
        is_whatsapp = conversation.ws_number_id is not None
        rules = _alert_rules(conversation, agent, organization)
        from api.ai_layers.models import AgentKind

        if agent.agent_kind == AgentKind.PLATFORM_ASSISTANT:
            from api.ai_layers.platform_tools import list_platform_tools

            tool_names = list_platform_tools()
        elif agent.agent_kind == AgentKind.COMPLIANCE_ASSISTANT:
            from api.ai_layers.compliance_tools import list_compliance_tools

            tool_names = list_compliance_tools()
        else:
            tool_names = effective_web_chat_tool_names(
                agent,
                actor_user_id=user.id,
                organization=organization,
                is_widget_chat=is_widget,
                is_whatsapp_chat=is_whatsapp,
                has_alert_rules=bool(rules),
            )
        resolved = resolve_tools(
            tool_names,
            conversation_id=str(conversation.id),
            user_id=user.id,
            agent_id=agent.id,
            agent_slug=agent.slug,
            current_agent_slug=agent.slug,
            organization_id=organization.id if organization else None,
            agent_slugs=agent_slugs,
            multiagentic_modality=multiagentic_modality,
            enabled_capabilities=list(tool_names),
            handoff_request={},
            is_whatsapp_chat=is_whatsapp,
            chat_widget_id=conversation.chat_widget_id,
        )
        provider = _agent_loop_provider_from_llm(agent.llm)
        if provider == "google":
            tool_payload = []
            for tool in resolved:
                parameters = tool["parameters"]
                if isinstance(parameters, dict):
                    schema = parameters
                else:
                    schema = parameters.model_json_schema()
                tool_payload.append(
                    {
                        "name": tool["name"],
                        "description": tool["description"],
                        "parameters": schema,
                    }
                )
        else:
            tool_payload = _openai_tool_definitions(resolved)

        inputs = _build_agent_loop_inputs(
            prev_messages=history,
            current_user_text=draft,
            current_user_attachments=attachment_rows,
            agent_slug=agent.slug,
            multiagentic_modality=multiagentic_modality,
        )
        if not draft and not attachment_rows and inputs and not (inputs[-1].get("content") or "").strip():
            inputs = inputs[:-1]

        llm = agent.llm
        turns.append(
            ComposerTurn(
                agent_slug=agent.slug,
                agent_name=agent.name,
                model_slug=llm.slug if llm else (agent.model_slug or "gpt-6-luna"),
                model_name=llm.name if llm else (agent.model_slug or ""),
                provider=provider,
                context_window=llm.context_window if llm else None,
                instructions=_instructions_for(
                    agent=agent,
                    conversation=conversation,
                    organization=organization,
                    actor_user_id=user.id,
                    tool_names=tool_names,
                    alert_rules=rules,
                    client_datetime=client_datetime,
                    is_whatsapp_chat=is_whatsapp,
                ),
                inputs=inputs,
                tools=tool_payload,
            )
        )
    return turns


def composer_context_payload(
    *,
    conversation,
    user,
    agent_slugs: list[str],
    draft_text: str,
    pending_attachments: list[dict],
    client_datetime: dict | None,
    multiagentic_modality: str,
) -> dict:
    organization_id = conversation.organization_id
    turns = build_composer_turns(
        conversation=conversation,
        user=user,
        agent_slugs=agent_slugs,
        draft_text=draft_text,
        pending_attachments=pending_attachments,
        client_datetime=client_datetime,
        multiagentic_modality=multiagentic_modality,
    )
    if not turns:
        return {"status": "unavailable", "agents": []}

    rows = []
    for turn in turns:
        counted = _redact_turn(turn, organization_id)
        try:
            tokens = count_turn(counted)
        except Exception:
            logger.exception(
                "composer context count failed agent=%s model=%s",
                turn.agent_slug,
                turn.model_slug,
            )
            continue
        rows.append(
            {
                "agent_slug": turn.agent_slug,
                "agent_name": turn.agent_name,
                "model_slug": turn.model_slug,
                "model_name": turn.model_name,
                "provider": turn.provider,
                "input_tokens": tokens,
                "context_window": turn.context_window,
                "percent": _percent(tokens, turn.context_window),
                "segments": _segments(counted, tokens),
            }
        )
    if not rows:
        return {"status": "unavailable", "agents": []}

    fullest = max(
        rows,
        key=lambda row: (
            row["percent"] is not None,
            row["percent"] or 0,
            row["input_tokens"],
        ),
    )
    return {
        "status": "ready",
        "input_tokens": fullest["input_tokens"],
        "context_window": fullest["context_window"],
        "percent": fullest["percent"],
        "model_name": fullest["model_name"],
        "model_slug": fullest["model_slug"],
        "agent_name": fullest["agent_name"],
        "agent_slug": fullest["agent_slug"],
        "segments": fullest["segments"],
        "agents": rows,
    }


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ComposerContextView(View):
    def post(self, request, *args, **kwargs):
        from api.ai_layers.access import get_user_organization
        from api.ai_layers.agent_task_helpers import (
            parse_client_datetime,
            validate_conversation_access,
        )
        from api.messaging.models import Conversation

        try:
            payload = json.loads(request.body or b"{}")
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON body"}, status=400)

        conversation_id = payload.get("conversation_id")
        agent_slugs = payload.get("agent_slugs")
        if not conversation_id:
            return JsonResponse({"error": "conversation_id is required"}, status=400)
        if not isinstance(agent_slugs, list):
            return JsonResponse({"error": "agent_slugs must be a list"}, status=400)
        slugs = [slug.strip() for slug in agent_slugs if isinstance(slug, str) and slug.strip()]
        slugs = slugs[:MAX_AGENTS]
        if not slugs:
            return JsonResponse({"error": "agent_slugs is required"}, status=400)

        draft = payload.get("draft_text") or ""
        if not isinstance(draft, str):
            return JsonResponse({"error": "draft_text must be a string"}, status=400)
        draft = draft[:MAX_DRAFT_CHARS]

        pending = payload.get("pending_attachments") or []
        if not isinstance(pending, list):
            return JsonResponse(
                {"error": "pending_attachments must be a list"},
                status=400,
            )
        pending_rows = []
        for item in pending[:MAX_PENDING_ATTACHMENTS]:
            if not isinstance(item, dict):
                continue
            pending_rows.append(
                {
                    "name": str(item.get("name") or "")[:300],
                    "type": str(item.get("type") or "attachment")[:120],
                }
            )

        modality = payload.get("multiagentic_modality") or "isolated"
        if modality not in ("isolated", "grupal"):
            return JsonResponse(
                {"error": "multiagentic_modality must be 'isolated' or 'grupal'"},
                status=400,
            )
        client_datetime, datetime_error = parse_client_datetime(
            payload.get("client_datetime")
        )
        if datetime_error is not None:
            return datetime_error

        try:
            conversation = Conversation.objects.select_related(
                "organization", "user"
            ).get(id=conversation_id)
        except Conversation.DoesNotExist:
            return JsonResponse({"error": "Conversation not found"}, status=404)

        user_org = get_user_organization(request.user)
        denied = validate_conversation_access(conversation, request.user, user_org)
        if denied is not None:
            return denied

        report = composer_context_payload(
            conversation=conversation,
            user=request.user,
            agent_slugs=slugs,
            draft_text=draft,
            pending_attachments=pending_rows,
            client_datetime=client_datetime,
            multiagentic_modality=modality,
        )
        return JsonResponse(report)
