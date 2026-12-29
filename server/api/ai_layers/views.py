from django.views import View
import json
from django.shortcuts import get_object_or_404
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from django.db.models import Q
from .models import Agent, AgentKind, LanguageModel, language_models_for_organization, AgentSession
from .serializers import (
    AgentSerializer,
    LanguageModelSerializer,
    AgentSessionSerializer,
    AgentSessionExecutionLogSerializer,
)
from api.authenticate.decorators.token_required import token_required
from api.ai_layers.agent_task_helpers import (
    clear_agent_task_active,
    is_agent_task_active_for_conversation,
    mark_agent_task_active,
    parse_client_datetime as _parse_client_datetime,
    parse_regenerate_message_id as _parse_regenerate_message_id,
    validate_conversation_access as _validate_conversation_access,
)
from api.ai_layers.agent_phrases import queue_outdated_phrases
from api.ai_layers.agent_task_dispatch import dispatch_conversation_agent_task
from api.authenticate.decorators.feature_flag_required import feature_flag_required
from api.authenticate.models import Organization
from api.providers.models import AIProvider
from rest_framework.parsers import JSONParser
from api.utils.color_printer import printer
from api.authenticate.models import UserProfile
from api.authenticate.services import FeatureFlagService
from faker import Faker
import random
from django.core.cache import cache
from django.contrib.auth.models import User
import logging

logger = logging.getLogger(__name__)

CACHE_TIMEOUT = 60 * 60 * 24

fake = Faker()

def _refresh_agent_description(agent, user):
    from api.ai_layers.tasks import refresh_agent_description_task

    refresh_agent_description_task.delay(agent.id, user.id)


def _invalidate_agent_cache_for_user_and_org(user, agent_organization=None):
    """
    Invalidate agent cache so updated agent data is reflected on next fetch.

    The GET endpoint uses cache key agent_data_{user_id}_{org_id} where org_id
    comes from the REQUESTING user's profile (their org or "no_org"), not the
    agent's. So we must invalidate using the requester's org.

    - For the requester: invalidate BOTH no_org and their org (covers personal
      agents when user has org, and org agents).
    - For org agents: also invalidate all org members (they see org agents).
    """
    from api.ai_layers.cache_utils import bump_agent_list_version_for_user, bump_agent_list_version_for_org_members

    from api.ai_layers.access import get_user_organization

    user_org = get_user_organization(user)
    bump_agent_list_version_for_user(user.id, str(user_org.id) if user_org else None)

    if not agent_organization:
        return

    bump_agent_list_version_for_org_members(agent_organization)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class AgentView(View):
    def get(self, request, *args, **kwargs):
        from api.ai_layers.access import (
            get_user_organization,
            get_user_organizations_for_access,
            accessible_agents_qs,
        )
        from api.ai_layers.cache_utils import get_agent_list_cache_key
        from api.ai_layers.models import AgentKind
        from api.authenticate.services import FeatureFlagService

        user = request.user
        user_org = get_user_organization(user)
        orgs_for_access = get_user_organizations_for_access(user)

        org_id = str(user_org.id) if user_org else "no_org"
        cache_key = get_agent_list_cache_key(user.id, org_id)
        cached_data = cache.get(cache_key)

        if cached_data:
            cached_agents = cached_data.get("agents") or []
            logger.info(
                "GET /agents cache_hit user_id=%s username=%s profile_org_id=%s "
                "cache_key=%s agent_count=%d agent_kinds=%s",
                user.id,
                user.username,
                org_id,
                cache_key,
                len(cached_agents),
                [
                    (a.get("slug"), a.get("agent_kind"))
                    for a in cached_agents
                ],
            )
            return JsonResponse(cached_data, safe=False)

        agents = accessible_agents_qs(user).prefetch_related("allowed_roles")

        platform_in_db = list(
            agents.filter(agent_kind=AgentKind.PLATFORM_ASSISTANT).values_list(
                "slug", "organization_id"
            )
        )
        platform_flag_checks = [
            {
                "org_id": str(o.id),
                "org_name": o.name,
                "is_owner": o.owner_id == user.id,
                **dict(
                    zip(
                        ("enabled", "reason"),
                        FeatureFlagService.is_feature_enabled(
                            "platform-assistant", organization=o, user=user
                        ),
                    )
                ),
            }
            for o in orgs_for_access
        ]

        models = language_models_for_organization(user_org)
        agents_data = AgentSerializer(agents, many=True, context={"request": request}).data
        models_data = LanguageModelSerializer(models, many=True).data

        response_payload = {"models": models_data, "agents": agents_data}

        logger.info(
            "GET /agents cache_miss user_id=%s username=%s profile_org_id=%s "
            "orgs_for_access=%s platform_flag_checks=%s platform_in_result=%s "
            "agent_count=%d slugs=%s",
            user.id,
            user.username,
            org_id,
            [{"id": str(o.id), "name": o.name} for o in orgs_for_access],
            platform_flag_checks,
            platform_in_db,
            len(agents_data),
            [(a.get("slug"), a.get("agent_kind")) for a in agents_data],
        )

        cache.set(cache_key, response_payload, timeout=CACHE_TIMEOUT)

        return JsonResponse(response_payload, safe=False)

    def put(self, request, *args, **kwargs):
        from api.authenticate.services import FeatureFlagService
        from api.authenticate.models import Role
        import uuid
        
        default_llm = {
            "provider": "openai",
            "slug": "gpt-5.2",
        }

        agent_slug = kwargs.get("slug")
        
        user_org = None
        if hasattr(request.user, 'profile') and request.user.profile.organization:
            user_org = request.user.profile.organization
        
        has_admin_flag, _ = FeatureFlagService.is_feature_enabled(
            "edit-organization-agent",
            organization=user_org,
            user=request.user
        )

        agent = _get_agent_for_user_mutation(request.user, agent_slug)

        if agent.agent_kind != AgentKind.CONVERSATIONAL_AGENT:
            return JsonResponse({"error": "This agent cannot be edited"}, status=403)

        can_edit = (agent.user == request.user) or (has_admin_flag and agent.organization == user_org)
        if not can_edit:
            return JsonResponse({"error": "You don't have permission to edit this agent"}, status=403)
        
        agent_payload = JSONParser().parse(request)

        access_mode = agent_payload.pop("access_mode", None)
        allowed_role_ids = agent_payload.pop("allowed_role_ids", None)

        llm_slug = agent_payload.get("llm", default_llm).get("slug")
        llm_provider = agent_payload.get("llm", default_llm).get("provider")
        available_models = language_models_for_organization(user_org)
        llm = available_models.filter(
            slug=llm_slug, provider__name__iexact=llm_provider
        ).first()
        if not llm:
            llm = available_models.filter(slug=llm_slug).first()
        if not llm:
            return JsonResponse(
                {"error": "Language model is not available for this organization"},
                status=400,
            )

        agent.llm = llm

        ownership = agent_payload.pop("ownership", None)
        if ownership is not None:
            can_set_ownership, _ = FeatureFlagService.is_feature_enabled(
                "set-agent-ownership", organization=user_org, user=request.user
            )
            is_org_owner = user_org and user_org.owner_id == request.user.id
            if not (can_set_ownership or is_org_owner):
                return JsonResponse(
                    {"error": "You don't have permission to change agent ownership"},
                    status=403,
                )

            old_org = agent.organization
            if ownership == "personal":
                agent.organization = None
                agent.user = request.user
            else:
                try:
                    target_org = Organization.objects.get(id=ownership)
                except Organization.DoesNotExist:
                    return JsonResponse({"error": "Organization not found"}, status=404)
                is_member = (
                    target_org.owner_id == request.user.id
                    or UserProfile.objects.filter(
                        user=request.user, organization=target_org
                    ).exists()
                )
                if not is_member:
                    return JsonResponse(
                        {"error": "You don't belong to this organization"}, status=403
                    )
                agent.organization = target_org
                agent.user = None

            if old_org and old_org != agent.organization:
                _invalidate_agent_cache_for_user_and_org(request.user, old_org)

            if agent.organization is None:
                agent.allowed_roles.clear()

        prompt_before = (agent.act_as, agent.system_prompt)
        description_before = agent.description
        serializer = AgentSerializer(agent, data=agent_payload, partial=True, context={"request": request})
        if serializer.is_valid():
            serializer.save()
            if (
                agent.agent_kind == AgentKind.CONVERSATIONAL_AGENT
                and (agent.act_as, agent.system_prompt) != prompt_before
                and agent.description == description_before
            ):
                _refresh_agent_description(agent, request.user)

            if agent.organization_id:
                if access_mode == "org_roles":
                    if not isinstance(allowed_role_ids, list):
                        return JsonResponse(
                            {"error": "allowed_role_ids must be a list when access_mode='org_roles'"},
                            status=400,
                        )
                    cleaned_ids = []
                    for rid in allowed_role_ids:
                        if not isinstance(rid, str) or not rid.strip():
                            continue
                        try:
                            cleaned_ids.append(str(uuid.UUID(rid)))
                        except Exception:
                            return JsonResponse({"error": f"Invalid role id: {rid}"}, status=400)
                    roles = list(Role.objects.filter(id__in=cleaned_ids, organization_id=agent.organization_id))
                    if len(roles) != len(set(cleaned_ids)):
                        return JsonResponse(
                            {"error": "One or more roles were not found for this organization"},
                            status=400,
                        )
                    agent.allowed_roles.set(roles)
                elif access_mode in ("org_all", None):
                    agent.allowed_roles.clear()
                else:
                    return JsonResponse({"error": "Invalid access_mode"}, status=400)
            else:
                agent.allowed_roles.clear()

            _invalidate_agent_cache_for_user_and_org(request.user, agent.organization)
            queue_outdated_phrases(agent, request.user)

            return JsonResponse(AgentSerializer(agent, context={"request": request}).data, status=200)
        return JsonResponse(serializer.errors, status=400)

    def post(self, request, *args, **kwargs):
        agent_payload = JSONParser().parse(request)

        serializer = AgentSerializer(data=agent_payload, context={"request": request})
        if serializer.is_valid():
            serializer.save(user=request.user)
            if not serializer.instance.description.strip():
                _refresh_agent_description(serializer.instance, request.user)
            queue_outdated_phrases(serializer.instance, request.user)

            _invalidate_agent_cache_for_user_and_org(
                request.user,
                serializer.instance.organization if serializer.instance else None,
            )

            return JsonResponse(serializer.data, status=201)
        return JsonResponse(serializer.errors, status=400)

    def delete(self, request, *args, **kwargs):
        from api.authenticate.services import FeatureFlagService
        
        agent_slug = kwargs.get("slug")
        
        user_org = None
        if hasattr(request.user, 'profile') and request.user.profile.organization:
            user_org = request.user.profile.organization
        
        has_admin_flag, _ = FeatureFlagService.is_feature_enabled(
            "edit-organization-agent",
            organization=user_org,
            user=request.user
        )

        agent = _get_agent_for_user_mutation(request.user, agent_slug)

        if agent.agent_kind != AgentKind.CONVERSATIONAL_AGENT:
            return JsonResponse({"error": "This agent cannot be deleted"}, status=403)

        can_delete = (agent.user == request.user) or (has_admin_flag and agent.organization == user_org)
        if not can_delete:
            return JsonResponse({"error": "You don't have permission to delete this agent"}, status=403)
        
        agent_org = agent.organization
        agent.delete()

        _invalidate_agent_cache_for_user_and_org(request.user, agent_org)

        return JsonResponse({"message": "Agent deleted successfully"})

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
@method_decorator(feature_flag_required("manage-llm"), name="dispatch")
class LanguageModelView(View):
    def post(self, request, *args, **kwargs):
        model_payload = JSONParser().parse(request)

        provider_name = str(model_payload.get("provider", "")).strip()
        slug = str(model_payload.get("slug", "")).strip()
        name = str(model_payload.get("name", "")).strip()
        pricing = model_payload.get("pricing")

        if not provider_name or not slug or not name:
            return JsonResponse(
                {"error": "provider, slug and name are required"},
                status=400,
            )

        if pricing is not None and not isinstance(pricing, dict):
            return JsonResponse(
                {"error": "pricing must be a JSON object"},
                status=400,
            )

        provider = AIProvider.objects.filter(name__iexact=provider_name).first()
        if not provider:
            return JsonResponse(
                {"error": f"Provider '{provider_name}' does not exist"},
                status=400,
            )

        if LanguageModel.objects.filter(slug=slug).exists():
            return JsonResponse(
                {"error": f"Language model with slug '{slug}' already exists"},
                status=409,
            )

        create_kwargs = {
            "provider": provider,
            "slug": slug,
            "name": name,
        }
        if pricing is not None:
            create_kwargs["pricing"] = pricing

        model = LanguageModel.objects.create(**create_kwargs)

        user_org = None
        if hasattr(request.user, "profile") and request.user.profile.organization:
            user_org = request.user.profile.organization
        _invalidate_agent_cache_for_user_and_org(request.user, user_org)

        return JsonResponse(LanguageModelSerializer(model).data, status=201)

    def delete(self, request, *args, **kwargs):
        slug = kwargs.get("slug")
        if not slug:
            return JsonResponse(
                {"error": "Model slug is required in the URL"},
                status=400,
            )

        try:
            model = LanguageModel.objects.select_related("provider").get(slug=slug)
        except LanguageModel.DoesNotExist:
            return JsonResponse(
                {"error": f"Language model '{slug}' not found"},
                status=404,
            )

        model_name = model.name
        model.delete()

        user_org = None
        if hasattr(request.user, "profile") and request.user.profile.organization:
            user_org = request.user.profile.organization
        _invalidate_agent_cache_for_user_and_org(request.user, user_org)

        return JsonResponse(
            {
                "status": "deleted",
                "deleted": model_name,
                "migrated_agents": migrated_count,
                "migrated_to": replacement.slug if replacement and migrated_count else None,
            }
        )

@csrf_exempt
@token_required
def regenerate_agent_description_view(request, slug):
    """
    POST /v1/ai_layers/agents/<slug>/regenerate-description/

    Regenerates Agent.description via LLM and persists it. Cost is billed to the
    agent's organization (or the user's personal wallet for personal agents).

    Optional JSON body fields (draft overrides for generation): name, act_as,
    system_prompt, salute.
    """
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    from api.ai_layers.agent_description import regenerate_agent_description

    user_org = None
    if hasattr(request.user, "profile") and request.user.profile.organization:
        user_org = request.user.profile.organization

    has_admin_flag, _ = FeatureFlagService.is_feature_enabled(
        "edit-organization-agent",
        organization=user_org,
        user=request.user,
    )

    agent = _get_agent_for_user_mutation(request.user, slug)
    if agent.agent_kind != AgentKind.CONVERSATIONAL_AGENT:
        return JsonResponse({"error": "This agent cannot be edited"}, status=403)

    can_edit = (agent.user == request.user) or (
        has_admin_flag and agent.organization == user_org
    )
    if not can_edit:
        return JsonResponse(
            {"error": "You don't have permission to edit this agent"},
            status=403,
        )

    try:
        body = JSONParser().parse(request) if request.body else {}
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}

    def _opt_str(key: str) -> str | None:
        val = body.get(key)
        if val is None:
            return None
        if not isinstance(val, str):
            return None
        return val

    try:
        description = regenerate_agent_description(
            agent,
            billing_user_id=request.user.id,
            name=_opt_str("name"),
            act_as=_opt_str("act_as"),
            system_prompt=_opt_str("system_prompt"),
            salute=_opt_str("salute"),
            persist=True,
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except Exception:
        logger.exception(
            "regenerate_agent_description failed slug=%s user=%s",
            slug,
            request.user.id,
        )
        return JsonResponse(
            {"error": "Failed to regenerate description"},
            status=500,
        )

    _invalidate_agent_cache_for_user_and_org(request.user, agent.organization)
    return JsonResponse(
        {
            "description": description,
            "agent": AgentSerializer(agent, context={"request": request}).data,
        },
        status=200,
    )


@csrf_exempt
@token_required
def get_formatted_system_prompt(request):
    body = json.loads(request.body)
    profile = UserProfile.objects.get(user=request.user)
    from api.ai_layers.access import accessible_agents_qs

    agent_slug = body.get("agent_slug", "useful-assistant")
    agent = accessible_agents_qs(request.user).filter(slug=agent_slug).first()
    if not agent:
        return JsonResponse({"error": "Agent not found or not accessible"}, status=404)
    system = agent.format_prompt(context=body.get("context"))
    if profile:
        system += profile.get_as_text()
    agent_data = AgentSerializer(agent, context={"request": request}).data
    agent_data["formatted"] = system
    return JsonResponse(agent_data)

@csrf_exempt
@token_required
def agent_tool_groups(request):
    """Grouped tool names for agent / chat / widget tool pickers."""
    from api.ai_layers.mcp_access import mcp_tool_preset_groups
    from api.ai_layers.tools import (
        USER_REQUIRED_TOOL_NAMES,
        WIDGET_UNAVAILABLE_TOOL_NAMES,
    )

    return JsonResponse(
        {
            "groups": mcp_tool_preset_groups(),
            "user_required": sorted(USER_REQUIRED_TOOL_NAMES),
            "widget_unavailable": sorted(WIDGET_UNAVAILABLE_TOOL_NAMES),
        }
    )

@csrf_exempt
@token_required
def create_random_agent(request):
    printer.yellow("Creating random agent")
    if request.method != "POST":
        return JsonResponse({"error": "Only POST requests are allowed."}, status=405)

    enabled, _ = FeatureFlagService.is_feature_enabled(
        "can-create-agents",
        user=request.user,
    )
    if not enabled:
        return JsonResponse(
            {
                "error": (
                    "You are not allowed to create agents. "
                    "The 'can-create-agents' feature is not enabled for you."
                ),
            },
            status=403,
        )

    name = fake.name()
    salute = fake.sentence()
    from api.ai_layers.access import get_user_organization

    available_models = list(
        language_models_for_organization(
            get_user_organization(request.user) if request.user.is_authenticated else None
        ).filter(slug__isnull=False).exclude(slug="")
    )
    if not available_models:
        return JsonResponse(
            {"error": "No language models available. Please configure LanguageModel entries."},
            status=400,
        )
    llm = random.choice(available_models)
    model_slug = llm.slug
    act_as = "You are a helpful assistant."
    user = request.user if request.user.is_authenticated else None
    printer.blue("User", user)
    agent = Agent(
        name=name,
        model_slug=model_slug,
        salute=salute,
        act_as=act_as,
        user=user,
        llm=llm,
    )

    agent.save()

    _invalidate_agent_cache_for_user_and_org(request.user, agent.organization)

    return JsonResponse(agent.serialize(), status=201)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class AgentTaskView(View):
    """
    Trigger an AgentLoop execution as a background Celery task.

    POST /api/ai-layers/agent-task/conversation/
    Body (JSON):
        - conversation_id (str, required): UUID of the conversation
        - agent_slugs (list[str], required): slugs of one or more Agents
        - user_inputs (list, required): list of input objects, e.g.
              [{"type": "input_text", "text": "Hello"}]
        - tool_names (list[str], optional): tool names from the registry (default []),
              shared by every agent in agent_slugs unless overridden below
        - tool_names_by_agent (object, optional): {agent_slug: tool_names} — overrides
              tool_names for the agents present as keys
        - multiagentic_modality (str, optional): "isolated" or "grupal" (default "isolated")
        - client_datetime (object, optional): user's browser clock for relative times, e.g.
              {"utc_iso": "...", "timezone": "Europe/Madrid", "local_datetime_long": "...",
               "locale": "es-ES"}

    The agent's system prompt and LLM model are resolved from the Agent model.
    Messages are always saved to the conversation.

    Also updates ``conversation.metadata.related_agents`` to match ``agent_slugs``
    (no ``can-edit-conversation-data`` check; agents were already access-checked).

    Returns 202 Accepted with {"task_id": ..., "status": "accepted"}
    """

    def post(self, request, *args, **kwargs):
        try:
            payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON body"}, status=400)

        conversation_id = payload.get("conversation_id")
        agent_slugs = payload.get("agent_slugs")
        user_inputs = payload.get("user_inputs")

        if not isinstance(agent_slugs, list):
            return JsonResponse(
                {"error": "agent_slugs must be a list of strings"},
                status=400,
            )
        slugs = [s for s in agent_slugs if isinstance(s, str) and s.strip()]

        missing = []
        if not conversation_id:
            missing.append("conversation_id")
        if not slugs:
            missing.append("agent_slugs (at least one agent required)")
        if not user_inputs or not isinstance(user_inputs, list):
            missing.append("user_inputs (must be a non-empty list)")

        if missing:
            return JsonResponse(
                {"error": f"Missing required fields: {', '.join(missing)}"},
                status=400,
            )

        logger.info(
            "AgentTaskView POST conversation=%s agents=%s modality=%s user_id=%s",
            conversation_id,
            slugs,
            payload.get("multiagentic_modality", "isolated"),
            getattr(request.user, "id", None),
        )
        try:
            dispatch_result = dispatch_conversation_agent_task(
                user=request.user,
                conversation_id=str(conversation_id),
                agent_slugs=slugs,
                user_inputs=user_inputs,
                tool_names=payload.get("tool_names", []),
                tool_names_by_agent=payload.get("tool_names_by_agent"),
                multiagentic_modality=payload.get("multiagentic_modality", "isolated"),
                client_datetime=payload.get("client_datetime"),
                regenerate_message_id=payload.get("regenerate_message_id"),
            )
        except Exception as exc:
            logger.exception(
                "AgentTaskView dispatch crashed conversation=%s agents=%s",
                conversation_id,
                slugs,
            )
            return JsonResponse(
                {
                    "error": "Failed to enqueue agent task",
                    "exception": type(exc).__name__,
                    "detail": str(exc),
                },
                status=500,
            )

        if not dispatch_result.ok:
            logger.warning(
                "AgentTaskView rejected conversation=%s status=%s body=%s",
                conversation_id,
                dispatch_result.response.status_code if dispatch_result.response else None,
                dispatch_result.response.content[:500] if dispatch_result.response else None,
            )
            return dispatch_result.response

        if dispatch_result.takeover:
            logger.info(
                "AgentTaskView takeover conversation=%s agent_skipped=%s",
                conversation_id,
                dispatch_result.agent_skipped,
            )
            return dispatch_result.response

        logger.info(
            "AgentTaskView accepted conversation=%s task_id=%s",
            conversation_id,
            dispatch_result.task_id,
        )
        return JsonResponse(
            {"task_id": dispatch_result.task_id, "status": "accepted"},
            status=202,
        )

def _get_agent_for_user_mutation(user, agent_slug):
    """Resolve an agent the user might attempt to edit/delete (incl. owned org)."""
    from api.ai_layers.access import get_user_organizations_for_access

    org_ids = [o.id for o in get_user_organizations_for_access(user)]
    qs = Agent.objects.filter(slug=agent_slug)
    if org_ids:
        qs = qs.filter(Q(user=user) | Q(organization_id__in=org_ids))
    else:
        qs = qs.filter(user=user)
    return get_object_or_404(qs)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PlatformAgentTaskView(View):
    """
    Trigger platform assistant execution (onboarding / org help).

    POST /api/ai_layers/agent-task/platform/
    Body (JSON):
        - conversation_id (str, required)
        - agent_slug (str, required): platform assistant for the user's org
        - user_inputs (list, required)
        - client_datetime (object, optional)
        - regenerate_message_id (int, optional)
    """

    def post(self, request, *args, **kwargs):
        from api.messaging.models import Conversation
        from api.messaging.takeover import (
            get_active_takeover,
            handle_inbound_during_takeover,
        )
        from api.ai_layers.access import accessible_agents_qs, get_user_organization
        from .platform_assistant_task import platform_assistant_task

        try:
            payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON body"}, status=400)

        conversation_id = payload.get("conversation_id")
        agent_slug = payload.get("agent_slug")
        user_inputs = payload.get("user_inputs")

        if not conversation_id:
            return JsonResponse({"error": "conversation_id is required"}, status=400)
        if not agent_slug or not isinstance(agent_slug, str):
            return JsonResponse({"error": "agent_slug is required"}, status=400)
        if not user_inputs or not isinstance(user_inputs, list):
            return JsonResponse(
                {"error": "user_inputs (must be a non-empty list) is required"},
                status=400,
            )

        for i, inp in enumerate(user_inputs):
            if not isinstance(inp, dict) or "type" not in inp:
                return JsonResponse(
                    {"error": f"user_inputs[{i}] must be an object with a 'type' field"},
                    status=400,
                )

        user = request.user
        user_org = get_user_organization(user)

        try:
            agent = accessible_agents_qs(user).get(
                slug=agent_slug.strip(),
                agent_kind=AgentKind.PLATFORM_ASSISTANT,
            )
        except Agent.DoesNotExist:
            return JsonResponse(
                {"error": "Platform assistant not found or not accessible"},
                status=404,
            )

        if not agent.organization_id:
            return JsonResponse(
                {"error": "Invalid platform assistant configuration"},
                status=500,
            )

        enabled, _ = FeatureFlagService.is_feature_enabled(
            "platform-assistant", organization=agent.organization, user=user
        )
        if not enabled:
            return JsonResponse(
                {"error": "Platform assistant is not enabled for your account"},
                status=403,
            )

        try:
            conversation = Conversation.objects.get(id=conversation_id)
        except Conversation.DoesNotExist:
            return JsonResponse({"error": "Conversation not found"}, status=404)

        conv_access_error = _validate_conversation_access(
            conversation, user, user_org or agent.organization
        )
        if conv_access_error:
            return conv_access_error

        active_takeover = get_active_takeover(conversation)
        if active_takeover:
            handle_inbound_during_takeover(
                conversation,
                active_takeover,
                user_inputs,
                message_metadata={"human_takeover": True, "channel": "chat_app"},
            )
            return JsonResponse(
                {"status": "accepted", "takeover": True, "agent_skipped": True},
                status=202,
            )

        from api.messaging.schemas import metadata_payload_for_related_agents

        conversation.metadata = metadata_payload_for_related_agents([agent.id])
        conversation.save(update_fields=["metadata", "updated_at"])

        client_datetime, client_dt_error = _parse_client_datetime(payload.get("client_datetime"))
        if client_dt_error:
            return client_dt_error

        regenerate_message_id, regen_error = _parse_regenerate_message_id(
            payload.get("regenerate_message_id"),
            conversation=conversation,
            user=user,
        )
        if regen_error:
            return regen_error

        from django.core.cache import cache

        cache.delete(f"cancel_task_{conversation_id}")
        mark_agent_task_active(str(conversation_id))

        task = platform_assistant_task.delay(
            conversation_id=str(conversation_id),
            user_inputs=user_inputs,
            agent_slug=agent.slug,
            user_id=user.id,
            regenerate_message_id=regenerate_message_id,
            client_datetime=client_datetime,
        )

        return JsonResponse(
            {"task_id": task.id, "status": "accepted"},
            status=202,
        )


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ComplianceAgentTaskView(View):
    """
    Trigger compliance assistant execution (KYB e-sign).

    POST /api/ai_layers/agent-task/compliance/
    Body (JSON):
        - conversation_id (str, required)
        - agent_slug (str, required): compliance assistant for the user's org
        - user_inputs (list, required)
        - client_datetime (object, optional)
        - regenerate_message_id (int, optional)
    """

    def post(self, request, *args, **kwargs):
        from api.messaging.models import Conversation
        from api.messaging.takeover import (
            get_active_takeover,
            handle_inbound_during_takeover,
        )
        from api.ai_layers.access import accessible_agents_qs, get_user_organization
        from .compliance_assistant_task import compliance_assistant_task

        try:
            payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON body"}, status=400)

        conversation_id = payload.get("conversation_id")
        agent_slug = payload.get("agent_slug")
        user_inputs = payload.get("user_inputs")

        if not conversation_id:
            return JsonResponse({"error": "conversation_id is required"}, status=400)
        if not agent_slug or not isinstance(agent_slug, str):
            return JsonResponse({"error": "agent_slug is required"}, status=400)
        if not user_inputs or not isinstance(user_inputs, list):
            return JsonResponse(
                {"error": "user_inputs (must be a non-empty list) is required"},
                status=400,
            )

        for i, inp in enumerate(user_inputs):
            if not isinstance(inp, dict) or "type" not in inp:
                return JsonResponse(
                    {"error": f"user_inputs[{i}] must be an object with a 'type' field"},
                    status=400,
                )

        user = request.user
        user_org = get_user_organization(user)

        try:
            agent = accessible_agents_qs(user).get(
                slug=agent_slug.strip(),
                agent_kind=AgentKind.COMPLIANCE_ASSISTANT,
            )
        except Agent.DoesNotExist:
            return JsonResponse(
                {"error": "Compliance assistant not found or not accessible"},
                status=404,
            )

        if not agent.organization_id:
            return JsonResponse(
                {"error": "Invalid compliance assistant configuration"},
                status=500,
            )

        if not getattr(agent.organization, "pld_access_enabled", False):
            return JsonResponse(
                {"error": "Compliance assistant is not enabled for this organization"},
                status=404,
            )

        try:
            conversation = Conversation.objects.get(id=conversation_id)
        except Conversation.DoesNotExist:
            return JsonResponse({"error": "Conversation not found"}, status=404)

        conv_access_error = _validate_conversation_access(
            conversation, user, user_org or agent.organization
        )
        if conv_access_error:
            return conv_access_error

        active_takeover = get_active_takeover(conversation)
        if active_takeover:
            handle_inbound_during_takeover(
                conversation,
                active_takeover,
                user_inputs,
                message_metadata={"human_takeover": True, "channel": "chat_app"},
            )
            return JsonResponse(
                {"status": "accepted", "takeover": True, "agent_skipped": True},
                status=202,
            )

        from api.messaging.schemas import compliance_conversation_metadata

        conversation.metadata = compliance_conversation_metadata(agent.id)
        conversation.save(update_fields=["metadata", "updated_at"])

        client_datetime, client_dt_error = _parse_client_datetime(payload.get("client_datetime"))
        if client_dt_error:
            return client_dt_error

        regenerate_message_id, regen_error = _parse_regenerate_message_id(
            payload.get("regenerate_message_id"),
            conversation=conversation,
            user=user,
        )
        if regen_error:
            return regen_error

        from django.core.cache import cache

        cache.delete(f"cancel_task_{conversation_id}")
        mark_agent_task_active(str(conversation_id))

        task = compliance_assistant_task.delay(
            conversation_id=str(conversation_id),
            user_inputs=user_inputs,
            agent_slug=agent.slug,
            user_id=user.id,
            regenerate_message_id=regenerate_message_id,
            client_datetime=client_datetime,
        )

        return JsonResponse(
            {"task_id": task.id, "status": "accepted"},
            status=202,
        )


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ComplianceConversationView(View):
    """
    Get or create the sticky compliance conversation for the current user.

    GET /api/ai_layers/compliance/conversation/
    POST /api/ai_layers/compliance/conversation/  — archive sticky thread, start a new one
    """

    def get(self, request, *args, **kwargs):
        from api.messaging.serializers import BigConversationSerializer
        from api.ai_layers.compliance_assistant import get_or_create_compliance_conversation

        conversation, error = get_or_create_compliance_conversation(request.user)
        if error == "not_provisioned" or conversation is None:
            return JsonResponse(
                {"error": "Compliance assistant is not enabled for this organization"},
                status=404,
            )
        data = BigConversationSerializer(
            conversation, context={"request": request}
        ).data
        return JsonResponse(data, status=200)

    def post(self, request, *args, **kwargs):
        from django.utils import timezone
        from api.messaging.serializers import BigConversationSerializer
        from api.ai_layers.compliance_assistant import restart_compliance_conversation

        conversation, archived, error = restart_compliance_conversation(request.user)
        if error == "not_provisioned" or conversation is None:
            return JsonResponse(
                {"error": "Compliance assistant is not enabled for this organization"},
                status=404,
            )

        now = timezone.now()
        for old in archived:
            AgentSession.objects.filter(
                conversation=old,
                ended_at__isnull=True,
                dismissed_at__isnull=True,
            ).update(dismissed_at=now)
            cache.set(f"cancel_task_{old.id}", True, timeout=300)
            clear_agent_task_active(str(old.id))

        data = BigConversationSerializer(
            conversation, context={"request": request}
        ).data
        return JsonResponse(data, status=200)


def _user_can_access_message(user, message):
    """Check if user can access the message's conversation (incl. WhatsApp threads)."""
    conv = message.conversation
    if not conv:
        return False
    from api.messaging.views import _user_can_access_conversation

    return _user_can_access_conversation(user, conv)

@csrf_exempt
@token_required
def agent_sessions_for_message(request):
    """
    GET /api/ai_layers/agent-sessions/?assistant_message_id=123
    Returns AgentSessions for the given assistant message, ordered by agent_index.
    User must have access to the message's conversation.
    """
    from api.messaging.models import Message

    msg_id = request.GET.get("assistant_message_id")
    if not msg_id:
        return JsonResponse(
            {"error": "assistant_message_id is required"}, status=400
        )
    try:
        msg_id = int(msg_id)
    except (TypeError, ValueError):
        return JsonResponse({"error": "assistant_message_id must be an integer"}, status=400)

    try:
        message = Message.objects.get(id=msg_id)
    except Message.DoesNotExist:
        return JsonResponse({"error": "Message not found"}, status=404)

    if not _user_can_access_message(request.user, message):
        return JsonResponse({"error": "Forbidden"}, status=403)

    sessions = AgentSession.objects.filter(
        assistant_message_id=msg_id
    ).order_by("agent_index")

    agent_sessions_data = AgentSessionSerializer(sessions, many=True).data
    return JsonResponse(agent_sessions_data, safe=False)

@csrf_exempt
@token_required
def agent_session_execution_log_for_message(request):
    """
    GET /api/ai_layers/agent-sessions/execution-log/?assistant_message_id=123
    Returns normalized execution logs for all AgentSessions linked to an
    assistant message, ordered by agent_index.
    """
    from api.messaging.models import Message

    msg_id = request.GET.get("assistant_message_id")
    if not msg_id:
        return JsonResponse(
            {"error": "assistant_message_id is required"}, status=400
        )
    try:
        msg_id = int(msg_id)
    except (TypeError, ValueError):
        return JsonResponse({"error": "assistant_message_id must be an integer"}, status=400)

    try:
        message = Message.objects.get(id=msg_id)
    except Message.DoesNotExist:
        return JsonResponse({"error": "Message not found"}, status=404)

    if not _user_can_access_message(request.user, message):
        return JsonResponse({"error": "Forbidden"}, status=403)

    sessions = AgentSession.objects.filter(
        assistant_message_id=msg_id
    ).order_by("agent_index")

    execution_log_data = AgentSessionExecutionLogSerializer(
        sessions, many=True, context={"request": request}
    ).data
    return JsonResponse({"sessions": execution_log_data}, safe=False)

@csrf_exempt
@token_required
def cancel_agent_task(request):
    """
    POST /api/ai_layers/agent-task/cancel/
    Body (JSON):
        - conversation_id (str, required): UUID of the conversation
    
    Finds the active AgentSession for this conversation and marks it as dismissed.
    """
    from django.utils import timezone
    from api.messaging.models import Conversation

    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON body"}, status=400)

    conversation_id = payload.get("conversation_id")
    if not conversation_id:
        return JsonResponse({"error": "conversation_id is required"}, status=400)

    try:
        conversation = Conversation.objects.get(id=conversation_id)
    except Conversation.DoesNotExist:
        return JsonResponse({"error": "Conversation not found"}, status=404)

    user = request.user
    from api.ai_layers.access import get_user_organization
    user_org = get_user_organization(user)
    is_owner = conversation.user_id == user.id
    is_org_member = (
        user_org is not None
        and conversation.organization_id is not None
        and conversation.organization_id == user_org.id
    )

    if not is_owner and not is_org_member:
        return JsonResponse(
            {"error": "You don't have access to this conversation"},
            status=403,
        )

    active_sessions = AgentSession.objects.filter(
        conversation=conversation, 
        ended_at__isnull=True,
        dismissed_at__isnull=True
    )
    
    updated_count = active_sessions.update(dismissed_at=timezone.now())

    from django.core.cache import cache
    cache.set(f"cancel_task_{conversation_id}", True, timeout=300)
    clear_agent_task_active(str(conversation_id))

    return JsonResponse(
        {"status": "success", "sessions_cancelled": updated_count}, 
        status=200
    )

@csrf_exempt
@token_required
def agent_task_status(request):
    """
    GET /api/ai_layers/agent-task/status/?conversation_id=<uuid>

    Returns whether an agent task is still active for the conversation.
    Used by the client as a polling fallback when websocket finish events are missed.
    """
    from api.messaging.models import Conversation

    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    conversation_id = request.GET.get("conversation_id")
    if not conversation_id:
        return JsonResponse({"error": "conversation_id is required"}, status=400)

    try:
        conversation = Conversation.objects.get(id=conversation_id)
    except Conversation.DoesNotExist:
        return JsonResponse({"error": "Conversation not found"}, status=404)

    user = request.user
    from api.ai_layers.access import get_user_organization

    user_org = get_user_organization(user)
    access_error = _validate_conversation_access(conversation, user, user_org)
    if access_error:
        return access_error

    from api.ai_layers.conversation_compaction import is_compacting

    active = is_agent_task_active_for_conversation(conversation)
    return JsonResponse(
        {
            "conversation_id": str(conversation.id),
            "active": active,
            "compacting": is_compacting(conversation.id),
        },
        status=200,
    )
