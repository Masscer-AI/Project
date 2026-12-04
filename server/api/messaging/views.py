from datetime import timedelta
from functools import reduce
from operator import or_
from django.utils import timezone
from django.db.models import Q, Count
from django.db.models.functions import Coalesce

from django.contrib.auth.models import User
from django.http import JsonResponse
from django.views import View
from .models import (
    Conversation,
    Message,
    MessageAttachment,
    SharedConversation,
    ChatWidget,
    WidgetVisitorSession,
    ConversationAlert,
    ConversationAlertRule,
    Tag,
    ScheduledConversationTask,
)
from .schemas import ConversationMetadata
from .serializers import (
    ConversationSerializer,
    MessageSerializer,
    BigConversationSerializer,
    WidgetConversationSummarySerializer,
    SharedConversationSerializer,
    ChatWidgetConfigSerializer,
    ChatWidgetSerializer,
    ConversationAlertSerializer,
    ConversationAlertRuleSerializer,
    TagSerializer,
)
from api.authenticate.models import Organization
from api.authenticate.services import FeatureFlagService
from django.core.exceptions import PermissionDenied
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
import base64
import json
from pydantic import ValidationError as PydanticValidationError

from api.ai_layers.access import accessible_agents_qs
from api.authenticate.decorators.token_required import token_required
from api.authenticate.decorators.widget_session_required import (
    create_widget_session_token,
    widget_session_required,
)
from api.ai_layers.tools import (
    canonical_tool_name,
    list_available_tools,
    resolve_allowed_tools,
)
from .widget_avatar_urls import clear_widget_uploaded_avatar
from .actions import transcribe_audio, complete_message
from .takeover import (
    CAN_REPLACE_AGENT_IN_CONVERSATIONS_FLAG,
    deliver_human_message,
    get_active_takeover,
    handle_inbound_during_takeover,
    release_takeover,
    start_takeover,
    user_can_replace_agent,
)
from django.core.files.storage import FileSystemStorage
import os
import uuid
from django.conf import settings
from django.core.cache import cache
import logging

logger = logging.getLogger(__name__)

CAN_EDIT_CONVERSATION_DATA_FLAG = "can-edit-conversation-data"
VIEW_ALERTS_FLAG = "view-alerts"

def _deny_unless_can_replace_agent(request, conversation=None):
    user = request.user
    if not user_can_replace_agent(user, conversation):
        return JsonResponse(
            {
                "message": (
                    f"The '{CAN_REPLACE_AGENT_IN_CONVERSATIONS_FLAG}' feature "
                    "is not enabled for you."
                ),
                "status": 403,
            },
            status=403,
        )
    return None

def _conversation_eligible_for_takeover(conversation, user) -> bool:
    if conversation.chat_widget_id or conversation.ws_number_id:
        return True
    if conversation.user_id and conversation.user_id != user.id:
        return True
    return False

def _resolve_organization_for_user_flag(user, conversation=None):
    if conversation is not None and getattr(conversation, "organization_id", None):
        return conversation.organization
    owned = Organization.objects.filter(owner=user).first()
    if owned:
        return owned
    if hasattr(user, "profile") and user.profile.organization_id:
        return Organization.objects.filter(pk=user.profile.organization_id).first()
    return None

def _deny_unless_can_edit_conversation_data(request, conversation=None):
    """Require can-edit-conversation-data to edit, delete, or truncate chat history."""
    user = request.user
    org = _resolve_organization_for_user_flag(user, conversation)
    enabled, _ = FeatureFlagService.is_feature_enabled(
        CAN_EDIT_CONVERSATION_DATA_FLAG,
        organization=org,
        user=user,
    )
    if not enabled:
        return JsonResponse(
            {
                "message": (
                    "You are not allowed to change conversation or message content. "
                    "The 'can-edit-conversation-data' feature is not enabled for you."
                ),
                "status": 403,
            },
            status=403,
        )
    return None

def _deny_unless_can_view_alerts(user):
    org = _resolve_organization_for_user_flag(user)
    enabled, _ = FeatureFlagService.is_feature_enabled(
        VIEW_ALERTS_FLAG, organization=org, user=user
    )
    if enabled:
        return None
    return JsonResponse(
        {
            "message": "You are not allowed to view alerts. The 'view-alerts' feature is not enabled for you.",
            "status": 403,
        },
        status=403,
    )

def _get_conversation_for_user(request, conversation_id):
    """
    Get conversation if the user has access (owns it or is org member).
    Returns (conversation, None) on success, or (None, JsonResponse) on 404.
    """
    try:
        conversation = Conversation.objects.select_related(
            "chat_widget",
            "organization",
            "ws_number",
            "ws_number__organization",
            "ws_contact",
            "ws_contact__user",
            "ws_contact__user__profile",
            "widget_visitor_session",
        ).get(id=conversation_id)
    except Conversation.DoesNotExist:
        return None, JsonResponse(
            {"message": "Conversation not found", "status": 404}, status=404
        )
    if conversation.status == "deleted":
        return None, JsonResponse(
            {"message": "Conversation not found", "status": 404}, status=404
        )
    user = request.user
    if _user_can_access_conversation(user, conversation):
        return conversation, None
    return None, JsonResponse(
        {"message": "Conversation not found", "status": 404}, status=404
    )

def _get_org_user_ids(user):
    """Get all user IDs in the user's organization(s). Returns None if user has no org (fallback to own only)."""
    owned_orgs = Organization.objects.filter(owner=user)
    member_orgs = Organization.objects.none()
    if hasattr(user, "profile") and user.profile.organization_id:
        member_orgs = Organization.objects.filter(id=user.profile.organization_id)
    orgs = (owned_orgs | member_orgs).distinct()
    if not orgs.exists():
        return None
    owner_ids = set(Organization.objects.filter(id__in=orgs).values_list("owner_id", flat=True))
    member_ids = set(
        User.objects.filter(profile__organization__in=orgs).values_list(
            "id", flat=True
        )
    )
    return list(owner_ids | member_ids)

def _organization_ids_accessible_by_user(user) -> list:
    """Org UUIDs the user owns or belongs to (via profile). Used for anonymous WhatsApp threads."""
    ids = list(Organization.objects.filter(owner=user).values_list("id", flat=True))
    prof = getattr(user, "profile", None)
    if prof and getattr(prof, "organization_id", None):
        oid = prof.organization_id
        if oid not in ids:
            ids.append(oid)
    return ids

def _org_member_user_ids(organization_id) -> list[int]:
    from api.messaging.organization_scope import org_member_user_ids

    return org_member_user_ids(organization_id)

def organization_conversations_q(organization_id) -> Q:
    from api.messaging.organization_scope import (
        organization_conversations_q as _organization_conversations_q,
    )

    return _organization_conversations_q(organization_id)

def exclude_compliance_conversations(qs):
    """Drop sticky compliance threads without hiding chats that have no surface key.

    ``exclude(metadata__surface="compliance")`` is wrong on JSONField: SQL
    ``NOT (surface = 'compliance')`` is unknown when the key is missing, so
    those rows disappear from the list.
    """
    return qs.exclude(metadata__contains={"surface": "compliance"})

def _user_can_access_conversation(user, conversation):
    if conversation.user_id == user.id:
        return True
    org_user_ids = _get_org_user_ids(user)
    widget_owner_id = (
        conversation.chat_widget.created_by_id if conversation.chat_widget else None
    )
    if org_user_ids and (
        conversation.user_id in org_user_ids
        or (conversation.user_id is None and widget_owner_id in org_user_ids)
    ):
        return True
    if (
        org_user_ids
        and conversation.user_id is None
        and conversation.ws_number_id is not None
    ):
        org_ids = _organization_ids_accessible_by_user(user)
        if conversation.organization_id and conversation.organization_id in org_ids:
            return True
        ws = conversation.ws_number if conversation.ws_number_id else None
        if ws:
            if ws.organization_id and ws.organization_id in org_ids:
                return True
            if ws.user_id and ws.user_id in org_user_ids:
                return True
    return False

def _whatsapp_line_filter_options(user) -> list[dict]:
    """WhatsApp Business lines visible to this user (for dashboard filters)."""
    from api.whatsapp.conversations import ws_number_visible_q
    from api.whatsapp.models import WSNumber

    lines = WSNumber.objects.filter(ws_number_visible_q(user)).order_by("name", "number")
    out: list[dict] = []
    for ws in lines:
        num = (ws.number or "").strip()
        if num and not num.startswith("+"):
            num = f"+{num}"
        name = (ws.name or "").strip()
        label = f"{name} ({num})" if name else num or f"Line {ws.id}"
        out.append({"id": ws.id, "label": label})
    return out

def _build_conversation_list_queryset(request, user):
    """
    Build the filtered, annotated, ordered queryset for conversation list.
    Returns a queryset or JsonResponse on validation error.
    """
    scope = request.GET.get("scope", "org")
    chat_widget_id = (request.GET.get("chat_widget_id") or "").strip()
    status_param = (request.GET.get("status") or "").strip().lower()

    if scope == "personal":
        conversations = Conversation.objects.filter(user=user)
    else:
        org_user_ids = _get_org_user_ids(user)
        org_org_ids = _organization_ids_accessible_by_user(user)
        if org_user_ids:
            conversations = Conversation.objects.filter(
                Q(user_id__in=org_user_ids)
                | Q(
                    user__isnull=True,
                    chat_widget__created_by_id__in=org_user_ids,
                )
                | (
                    Q(user__isnull=True, ws_number__isnull=False)
                    & (
                        Q(organization_id__in=org_org_ids)
                        | Q(ws_number__organization_id__in=org_org_ids)
                        | Q(ws_number__user_id__in=org_user_ids)
                    )
                )
            )
        else:
            conversations = Conversation.objects.filter(user=user)

    conversations = exclude_compliance_conversations(conversations)

    if status_param in ("", "active_inactive"):
        conversations = conversations.filter(status__in=["active", "inactive"])
    elif status_param == "all":
        conversations = conversations.exclude(status="deleted")
    elif status_param in ("active", "inactive", "archived", "deleted"):
        conversations = conversations.filter(status=status_param)
    else:
        return JsonResponse(
            {
                "message": "status must be one of: active_inactive, all, active, inactive, archived, deleted",
                "status": 400,
            },
            status=400,
        )

    if chat_widget_id:
        if chat_widget_id.lower() == "none":
            conversations = conversations.filter(chat_widget__isnull=True)
        else:
            try:
                widget_id = int(chat_widget_id)
                conversations = conversations.filter(chat_widget_id=widget_id)
            except ValueError:
                return JsonResponse(
                    {
                        "message": "chat_widget_id must be an integer or 'none'",
                        "status": 400,
                    },
                    status=400,
                )

    ws_number_id_param = (request.GET.get("ws_number_id") or "").strip()
    if ws_number_id_param:
        try:
            ws_number_id = int(ws_number_id_param)
        except ValueError:
            return JsonResponse(
                {"message": "ws_number_id must be an integer", "status": 400},
                status=400,
            )
        from api.whatsapp.conversations import ws_number_visible_q
        from api.whatsapp.models import WSNumber

        if WSNumber.objects.filter(ws_number_visible_q(user), id=ws_number_id).exists():
            conversations = conversations.filter(ws_number_id=ws_number_id)
        else:
            conversations = conversations.none()

    channel = (request.GET.get("channel") or "").strip().lower()
    if channel == "whatsapp":
        conversations = conversations.filter(ws_number__isnull=False)
    elif channel == "widget":
        conversations = conversations.filter(chat_widget__isnull=False)
    elif channel == "app":
        conversations = conversations.filter(
            user__isnull=False,
            chat_widget__isnull=True,
            ws_number__isnull=True,
        )
    elif channel not in ("", "all"):
        return JsonResponse(
            {
                "message": "channel must be one of: all, app, widget, whatsapp",
                "status": 400,
            },
            status=400,
        )

    search = (request.GET.get("search") or "").strip()
    if search:
        search_q = Q()
        if search:
            search_q = (
                Q(title__icontains=search)
                | Q(id__icontains=search)
                | Q(summary__icontains=search)
                | Q(whatsapp_user_number__icontains=search)
            )
        conversations = conversations.filter(search_q)

    user_id_param = (request.GET.get("user_id") or "").strip()
    if user_id_param and user_id_param.isdigit():
        conversations = conversations.filter(user_id=int(user_id_param))

    date_from = (request.GET.get("date_from") or "").strip()
    if date_from:
        try:
            from datetime import datetime as dt_module
            if len(date_from) == 10 and date_from[4] == "-" and date_from[7] == "-":
                dt = dt_module.strptime(date_from, "%Y-%m-%d")
            else:
                dt = dt_module.fromisoformat(date_from.replace("Z", "+00:00"))
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt)
            conversations = conversations.filter(created_at__gte=dt)
        except (ValueError, TypeError):
            pass
    date_to = (request.GET.get("date_to") or "").strip()
    if date_to:
        try:
            from datetime import datetime as dt_module
            if len(date_to) == 10 and date_to[4] == "-" and date_to[7] == "-":
                dt = dt_module.strptime(date_to, "%Y-%m-%d").replace(
                    hour=23, minute=59, second=59, microsecond=999999
                )
            else:
                dt = dt_module.fromisoformat(date_to.replace("Z", "+00:00"))
                dt = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt)
            conversations = conversations.filter(created_at__lte=dt)
        except (ValueError, TypeError):
            pass

    tags_param = (request.GET.get("tags") or "").strip()
    if tags_param:
        tag_ids = []
        for x in tags_param.split(","):
            if x.strip().isdigit():
                tag_ids.append(int(x.strip()))
        if tag_ids:
            tag_qs = [Q(tags__contains=[tid]) for tid in tag_ids]
            conversations = conversations.filter(reduce(or_, tag_qs))

    agents_param = (request.GET.get("agents") or "").strip()
    if agents_param:
        agent_ids = []
        for x in agents_param.split(","):
            if x.strip().isdigit():
                agent_ids.append(int(x.strip()))
        if agent_ids:
            agent_qs = [
                Q(metadata__related_agents__contains=[{"id": agent_id}])
                for agent_id in agent_ids
            ]
            conversations = conversations.filter(reduce(or_, agent_qs))

    alert_rules_param = (request.GET.get("alert_rules") or "").strip()
    if alert_rules_param:
        rule_ids = [x.strip() for x in alert_rules_param.split(",") if x.strip()]
        if rule_ids:
            conversations = conversations.filter(
                alerts__alert_rule_id__in=rule_ids
            ).distinct()

    conversations = conversations.annotate(
        msg_count=Count("messages"),
        last_interaction_at=Coalesce("last_message_at", "created_at"),
    )
    min_messages = request.GET.get("min_messages")
    if min_messages is not None and str(min_messages).strip().isdigit():
        min_val = max(1, int(min_messages))
        conversations = conversations.filter(msg_count__gte=min_val)
    else:
        conversations = conversations.filter(msg_count__gt=0)
    max_messages = request.GET.get("max_messages")
    if max_messages is not None and str(max_messages).isdigit():
        conversations = conversations.filter(msg_count__lte=int(max_messages))

    order_by, direction, err = _conversation_list_order(request)
    if err:
        return err
    conversations = conversations.order_by(
        *_conversation_list_order_fields(order_by, direction)
    )

    return conversations


def _conversation_list_order(request):
    """
    Dashboard sends order_by. Older clients still send sort_by / messages_sort,
    which keep sorting by creation time or message count.
    """
    order_by = (request.GET.get("order_by") or "").strip().lower()
    order_dir = (request.GET.get("order_dir") or "").strip().lower()
    messages_sort = (request.GET.get("messages_sort") or "none").lower()
    sort_by = (request.GET.get("sort_by") or "").strip().lower()

    if order_by:
        if order_by not in ("last_interaction", "created_at", "messages"):
            return None, None, JsonResponse(
                {
                    "message": "order_by must be one of: last_interaction, created_at, messages",
                    "status": 400,
                },
                status=400,
            )
        if order_dir not in ("", "asc", "desc"):
            return None, None, JsonResponse(
                {"message": "order_dir must be asc or desc", "status": 400},
                status=400,
            )
        return order_by, order_dir or "desc", None

    if messages_sort in ("asc", "desc"):
        return "messages", messages_sort, None
    if sort_by == "oldest":
        return "created_at", "asc", None
    return "created_at", "desc", None


def _conversation_list_order_fields(order_by: str, direction: str) -> tuple[str, ...]:
    descending = direction != "asc"
    tie = "-id" if descending else "id"
    if order_by == "messages":
        primary = "-msg_count" if descending else "msg_count"
        secondary = "-last_interaction_at" if descending else "last_interaction_at"
        return primary, secondary, tie
    if order_by == "created_at":
        primary = "-created_at" if descending else "created_at"
        return primary, tie
    primary = "-last_interaction_at" if descending else "last_interaction_at"
    return primary, tie

def _rate_limit_widget_request(
    *,
    request,
    scope_key: str,
    limit: int,
    window_seconds: int,
):
    remote_addr = request.META.get("REMOTE_ADDR", "unknown")
    key = f"widget-rate:{scope_key}:{remote_addr}"
    current = cache.get(key)
    if current is None:
        cache.set(key, 1, timeout=window_seconds)
        return None
    if int(current) >= limit:
        return JsonResponse(
            {"error": "Too many requests. Please try again later."},
            status=429,
        )
    cache.incr(key)
    return None

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ConversationStatsView(View):
    """Separate endpoint for dashboard metrics. Accepts same filters as list for consistency."""

    def get(self, request):
        user = request.user
        conversations = _build_conversation_list_queryset(request, user)
        if isinstance(conversations, JsonResponse):
            return conversations

        total_conversations = conversations.count()
        agg = conversations.aggregate(total_msgs=Count("messages"))
        total_messages = agg.get("total_msgs") or 0

        now = timezone.now()
        week_ago = now - timedelta(days=7)
        last_7_days = conversations.filter(created_at__gte=week_ago).count()

        from django.db.models.functions import TruncDate
        last_7_days_breakdown = list(
            conversations.filter(created_at__gte=week_ago)
            .annotate(day=TruncDate("created_at"))
            .values("day")
            .annotate(count=Count("id"))
            .values_list("day", "count")
        )
        day_counts = {str(d): c for d, c in last_7_days_breakdown if d}
        week_points = []
        for i in range(7):
            d = (now - timedelta(days=(6 - i))).date()
            week_points.append({"date": d.isoformat(), "count": day_counts.get(str(d), 0)})

        top_users_rows = (
            conversations.exclude(user_id__isnull=True)
            .values("user_id")
            .annotate(
                conv_count=Count("id", distinct=True),
                msg_count=Count("messages"),
            )
            .order_by("-conv_count", "-msg_count")[:5]
        )
        user_ids = [r["user_id"] for r in top_users_rows]
        user_map = {u.id: u.username for u in User.objects.filter(id__in=user_ids)}
        top_users = [
            {
                "user_id": r["user_id"],
                "label": user_map.get(r["user_id"]) or f"User {r['user_id']}",
                "conversations": r["conv_count"],
                "messages": r["msg_count"],
            }
            for r in top_users_rows
        ]

        return JsonResponse(
            {
                "total_conversations": total_conversations,
                "total_messages": total_messages,
                "last_7_days": last_7_days,
                "last_7_days_breakdown": week_points,
                "top_users": top_users,
            },
            safe=False,
        )

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ConversationView(View):
    def get(self, request, *args, **kwargs):
        user = request.user
        conversation_id = kwargs.get("id")
        if conversation_id:
            conversation, err = _get_conversation_for_user(request, conversation_id)
            if err:
                return err
            serialized_conversation = BigConversationSerializer(
                conversation, context={"request": request}
            ).data
            return JsonResponse(serialized_conversation, safe=False)
        else:
            conversations = _build_conversation_list_queryset(request, user)
            if isinstance(conversations, JsonResponse):
                return conversations

            user_ids = list(
                conversations.values_list("user_id", flat=True).distinct()
            )[:100]
            user_ids = [uid for uid in user_ids if uid is not None]
            user_options = (
                list(User.objects.filter(id__in=user_ids).values("id", "username"))
                if user_ids
                else []
            )

            limit = min(max(1, int(request.GET.get("limit", 50))), 100)
            offset = max(0, int(request.GET.get("offset", 0)))
            total = conversations.count()
            conversations = conversations[offset : offset + limit]

            serialized_conversations = ConversationSerializer(
                conversations, many=True, context={"request": request}
            ).data

            return JsonResponse(
                {
                    "results": serialized_conversations,
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                    "has_next": offset + limit < total,
                    "filter_options": {
                        "users": [
                            {"id": u["id"], "label": u["username"] or f"User {u['id']}"}
                            for u in user_options
                        ],
                        "whatsapp_lines": _whatsapp_line_filter_options(user),
                    },
                },
                safe=False,
            )

    def post(self, request, *args, **kwargs):
        from api.authenticate.services import FeatureFlagService

        user = request.user
        if user is not None:
            enabled, _ = FeatureFlagService.is_feature_enabled(
                "can-use-chat", user=user
            )
            if not enabled:
                return JsonResponse(
                    {"error": "The 'can-use-chat' feature is not enabled."},
                    status=403,
                )

        existing_conversation = exclude_compliance_conversations(
            Conversation.objects.filter(
                user=user, messages__isnull=True, status__in=["active", "inactive"]
            )
        ).first()
        if existing_conversation:
            conversation_data = BigConversationSerializer(existing_conversation, context={'request': request}).data
            return JsonResponse(conversation_data, status=200)

        conversation = Conversation.objects.create(user=user)
        conversation_data = BigConversationSerializer(conversation, context={'request': request}).data
        return JsonResponse(conversation_data, status=201)

    def put(self, request, *args, **kwargs):
        user = request.user
        update_payload = json.loads(request.body)
        conversation_id = kwargs.get("id")

        conversation, err = _get_conversation_for_user(request, conversation_id)
        if err:
            return err

        regenerate = update_payload.get("regenerate", None)
        if regenerate:
            deny = _deny_unless_can_edit_conversation_data(request, conversation)
            if deny:
                return deny
            conversation.cut_from(regenerate["user_message_id"])
            return JsonResponse({"status": "regenerated"})

        deny = _deny_unless_can_edit_conversation_data(request, conversation)
        if deny:
            return deny

        try:
            if "tags" in update_payload:
                raw_tags = update_payload["tags"]
                if not isinstance(raw_tags, list):
                    return JsonResponse(
                        {"message": "Tags must be a list of tag IDs"}, status=400
                    )
                tag_ids = []
                for t in raw_tags:
                    try:
                        tag_ids.append(int(t))
                    except (ValueError, TypeError):
                        continue
                if tag_ids:
                    valid_ids = list(
                        Tag.objects.filter(id__in=tag_ids, enabled=True)
                        .values_list("id", flat=True)
                    )
                else:
                    valid_ids = []
                update_payload["tags"] = valid_ids

            if "summary" in update_payload:
                raw_summary = update_payload["summary"]
                if raw_summary is not None and not isinstance(raw_summary, str):
                    return JsonResponse(
                        {"message": "summary must be a string or null"},
                        status=400,
                    )
                if isinstance(raw_summary, str):
                    trimmed = raw_summary.strip()
                    update_payload["summary"] = trimmed[:12000] if trimmed else None
                else:
                    update_payload["summary"] = None

            if "metadata" in update_payload:
                raw_meta = update_payload["metadata"]
                if raw_meta is None:
                    update_payload["metadata"] = {}
                    raw_meta = {}
                if not isinstance(raw_meta, dict):
                    return JsonResponse(
                        {"message": "metadata must be a JSON object"},
                        status=400,
                    )
                try:
                    meta_model = ConversationMetadata.model_validate(raw_meta)
                except PydanticValidationError as exc:
                    return JsonResponse(
                        {"message": "Invalid metadata", "errors": exc.errors()},
                        status=400,
                    )
                allowed_agent_ids = set(
                    accessible_agents_qs(user).values_list("id", flat=True)
                )
                for ra in meta_model.related_agents:
                    if ra.id not in allowed_agent_ids:
                        return JsonResponse(
                            {
                                "message": f"Agent id {ra.id} is not accessible for this user",
                            },
                            status=403,
                        )
                update_payload["metadata"] = meta_model.model_dump(mode="json", exclude_none=True)

            ALLOWED_FIELDS = {
                "title",
                "tags",
                "background_image_src",
                "summary",
                "metadata",
            }
            for key, value in update_payload.items():
                if key in ALLOWED_FIELDS:
                    setattr(conversation, key, value)

            conversation.save()

            serialized_data = ConversationSerializer(conversation, context={'request': request}).data
            return JsonResponse(serialized_data, status=200)
        except Conversation.DoesNotExist:
            return JsonResponse(
                {"message": "Conversation not found", "status": 404}, status=404
            )

    def delete(self, request, *args, **kwargs):
        conversation_id = kwargs.get("id")
        conversation, err = _get_conversation_for_user(request, conversation_id)
        if err:
            return err
        deny = _deny_unless_can_edit_conversation_data(request, conversation)
        if deny:
            return deny
        conversation.status = "deleted"
        conversation.deleted_at = timezone.now()
        conversation.save(update_fields=["status", "deleted_at", "updated_at"])
        return JsonResponse({"status": "deleted"})

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ConversationBulkView(View):
    def post(self, request, *args, **kwargs):
        try:
            bulk_action_payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({"message": "Invalid JSON", "status": 400}, status=400)

        action = (bulk_action_payload.get("action") or "").strip().lower()
        conversation_ids = bulk_action_payload.get("conversation_ids") or []
        if action not in ("archive", "unarchive", "delete"):
            return JsonResponse(
                {"message": "action must be archive, unarchive, or delete", "status": 400},
                status=400,
            )
        if not isinstance(conversation_ids, list) or not conversation_ids:
            return JsonResponse(
                {"message": "conversation_ids must be a non-empty list", "status": 400},
                status=400,
            )

        updated = 0
        skipped = 0
        now = timezone.now()
        inactive_threshold = now - timedelta(days=30)
        user = request.user
        conversations = Conversation.objects.filter(id__in=conversation_ids).select_related(
            "chat_widget", "ws_number"
        )
        by_id = {str(c.id): c for c in conversations}

        for conv_id in conversation_ids:
            conversation = by_id.get(str(conv_id))
            if not conversation:
                skipped += 1
                continue
            if not _user_can_access_conversation(user, conversation):
                skipped += 1
                continue

            if action == "archive":
                conversation.status = "archived"
                conversation.archived_at = now
                conversation.deleted_at = None
            elif action == "unarchive":
                is_recent = bool(
                    conversation.last_message_at and conversation.last_message_at >= inactive_threshold
                )
                conversation.status = "active" if is_recent else "inactive"
                conversation.archived_at = None
                conversation.deleted_at = None
            else:
                conversation.status = "deleted"
                conversation.deleted_at = now
            conversation.save(update_fields=["status", "archived_at", "deleted_at", "updated_at"])
            updated += 1

        return JsonResponse(
            {"status": "ok", "action": action, "updated": updated, "skipped": skipped},
            status=200,
        )

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class MessageView(View):
    def post(self, request, *args, **kwargs):
        try:
            message_payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse(
                {"message": "Invalid JSON", "status": 400}, status=400
            )
        conversation_id = message_payload.get("conversation")

        if not conversation_id:
            return JsonResponse(
                {"message": "conversation is required", "status": 400}, status=400
            )

        try:
            conversation = Conversation.objects.get(
                id=conversation_id, user=request.user
            )
        except Conversation.DoesNotExist:
            return JsonResponse(
                {"message": "Conversation not found", "status": 404}, status=404
            )

        if not conversation.title and message_payload.get("type") == "assistant":
            logger.info(
                "MessageView.post scheduling generate_title (REST assistant message): "
                "conversation_id=%s",
                conversation_id,
            )
            conversation.generate_title()

        serializer = MessageSerializer(data=message_payload)

        if serializer.is_valid():
            serializer.save()
            return JsonResponse(serializer.data, status=201)
        else:
            return JsonResponse(serializer.errors, status=400)

    def put(self, request, *args, **kwargs):
        message_payload = json.loads(request.body)
        message_id = kwargs.get("id")

        try:
            message = Message.objects.select_related("conversation").get(
                id=message_id, conversation__user=request.user
            )
        except Message.DoesNotExist:
            return JsonResponse(
                {"message": "Message not found", "status": 404}, status=404
            )

        deny = _deny_unless_can_edit_conversation_data(request, message.conversation)
        if deny:
            return deny

        serializer = MessageSerializer(message, data=message_payload, partial=True)

        if serializer.is_valid():
            serializer.save()
            return JsonResponse({"status": "updated"})
        else:
            return JsonResponse(serializer.errors, status=400)

    def delete(self, request, *args, **kwargs):
        message_id = kwargs.get("id")

        try:
            message = Message.objects.select_related("conversation").get(
                id=message_id, conversation__user=request.user
            )
            deny = _deny_unless_can_edit_conversation_data(
                request, message.conversation
            )
            if deny:
                return deny
            message.delete()
            return JsonResponse({"status": "deleted"})
        except Message.DoesNotExist:
            return JsonResponse(
                {"message": "Message not found", "status": 404}, status=404
            )

@csrf_exempt
def upload_audio(request):
    if request.method == "POST" and request.FILES.get("audio_file"):
        audio_file = request.FILES["audio_file"]

        random_filename = f"{uuid.uuid4()}{os.path.splitext(audio_file.name)[1]}"

        fs = FileSystemStorage(
            location=os.path.join(settings.MEDIA_ROOT, "audio_files")
        )
        filename = fs.save(random_filename, audio_file)
        file_path = fs.path(filename)

        transcription = transcribe_audio(file_path)

        return JsonResponse(
            {
                "transcription": transcription,
            }
        )

    return JsonResponse({"error": "Invalid request"}, status=400)

def _widget_allow_visitor_attachments(widget: ChatWidget) -> bool:
    style = getattr(widget, "style", None) or {}
    if not isinstance(style, dict):
        return False
    return bool(style.get("allow_visitor_attachments"))

_TEXT_EXTENSIONS = {
    "csv",
    "tsv",
    "json",
    "jsonl",
    "ndjson",
    "md",
    "markdown",
    "txt",
    "text",
    "log",
    "yml",
    "yaml",
    "xml",
    "html",
    "htm",
    "css",
    "js",
    "jsx",
    "mjs",
    "cjs",
    "ts",
    "tsx",
    "py",
    "sql",
    "ini",
    "cfg",
    "conf",
    "toml",
    "env",
    "rst",
    "tex",
    "sh",
    "bash",
    "bat",
    "ps1",
    "svg",
    "graphql",
    "gql",
}


def _filename_text_ext(name: str) -> str:
    base = (name or "").lower().rsplit("/", 1)[-1]
    if "." not in base:
        return ""
    ext = base.rsplit(".", 1)[-1]
    return ext if ext in _TEXT_EXTENSIONS else ""


def _infer_data_url_attachment_ext(header: str, name: str, raw: bytes) -> str:
    """Resolve a storage extension from a data-URL header, filename, and magic bytes."""
    header = header or ""
    name = (name or "").lower()
    named = _filename_text_ext(name)
    if named:
        return named
    ext = "bin"
    if "image/png" in header or "png" in header:
        ext = "png"
    elif "image/jpeg" in header or "jpeg" in header or "jpg" in header:
        ext = "jpg"
    elif "image/gif" in header or "gif" in header:
        ext = "gif"
    elif "image/webp" in header or "webp" in header:
        ext = "webp"
    elif "audio" in header:
        ext = "webm" if "webm" in header else "mp3" if "mp3" in header else "wav"
    elif "application/pdf" in header or "pdf" in header:
        ext = "pdf"
    elif "wordprocessingml" in header or "docx" in header:
        ext = "docx"
    elif "spreadsheetml" in header or "xlsx" in header:
        ext = "xlsx"
    elif "ms-excel" in header or "msexcel" in header:
        ext = "xls"
    elif "msword" in header or "doc" in header:
        ext = "doc"
    elif "text/plain" in header or "plain" in header:
        ext = "txt"
    elif "text/html" in header or "html" in header:
        ext = "html"
    elif "application/xml" in header or "text/xml" in header:
        ext = "xml"

    if ext == "xls" and raw.startswith(b"PK\x03\x04"):
        return "xlsx"
    if ext != "bin":
        return ext
    if name.endswith(".xml"):
        return "xml"
    if name.endswith(".xlsx") or name.endswith(".xlsm"):
        return "xlsx"
    if name.endswith(".xls"):
        return "xls"
    if raw.startswith(b"\xd0\xcf\x11\xe0"):
        return "xls"
    if raw.startswith(b"PK\x03\x04") and any(
        token in name for token in ("xls", "sheet", "excel")
    ):
        return "xlsx"
    return "bin"


def _create_attachments_from_data_urls(request, conversation, user, attachments_data):
    """
    Create MessageAttachment rows from data URL payloads.

    Returns:
        (result_list, None) on success, or (None, JsonResponse) on validation/storage error.
    """
    if not attachments_data or not isinstance(attachments_data, list):
        return None, JsonResponse(
            {"error": "attachments must be a non-empty list"}, status=400
        )

    from django.core.files.base import ContentFile

    created_attachments = []
    for i, att in enumerate(attachments_data):
        if not isinstance(att, dict):
            return None, JsonResponse(
                {"error": f"attachments[{i}] must be an object"}, status=400
            )
        content = att.get("content", "")

        if not content or not content.startswith("data:"):
            return None, JsonResponse(
                {
                    "error": f"attachments[{i}].content must be a data URL (data:...;base64,...)"
                },
                status=400,
            )

        try:
            header, b64_data = content.split(",", 1)
            raw = base64.b64decode(b64_data)
        except Exception as e:
            return None, JsonResponse(
                {"error": f"attachments[{i}] invalid base64: {e}"}, status=400
            )

        ext = _infer_data_url_attachment_ext(header, att.get("name") or "", raw)
        file_obj = ContentFile(raw, name=f"{uuid.uuid4().hex}.{ext}")
        if att.get("content_type"):
            content_type = att["content_type"]
        elif ext in ("png", "jpg", "gif", "webp"):
            content_type = f"image/{ext}"
        elif ext in ("webm", "mp3", "wav"):
            content_type = f"audio/{ext}"
        elif ext == "pdf":
            content_type = "application/pdf"
        elif ext == "docx":
            content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        elif ext == "xlsx":
            content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif ext == "xls":
            content_type = "application/vnd.ms-excel"
        elif ext == "doc":
            content_type = "application/msword"
        elif ext == "txt":
            content_type = "text/plain"
        elif ext == "html":
            content_type = "text/html"
        elif ext == "xml":
            content_type = "application/xml"
        elif ext == "csv":
            content_type = "text/csv"
        elif ext == "json":
            content_type = "application/json"
        elif ext in _TEXT_EXTENSIONS:
            header_type = header.split(";", 1)[0].replace("data:", "").strip().lower()
            content_type = header_type if header_type.startswith("text/") else "text/plain"
        else:
            content_type = "application/octet-stream"
        raw_name = str(att.get("name") or "").strip().replace("\\", "/").split("/")[-1][:255]
        attachment = MessageAttachment.objects.create(
            conversation=conversation,
            user=user,
            kind="file",
            file=file_obj,
            content_type=content_type,
            metadata={"name": raw_name} if raw_name else {},
        )
        from api.compliance.folio import ingest_compliance_attachment

        ingest_compliance_attachment(attachment, actor=user)
        url = request.build_absolute_uri(attachment.file.url)
        created_attachments.append({"id": str(attachment.id), "url": url})

    return created_attachments, None

@csrf_exempt
@token_required
def upload_message_attachments(request):
    """
    Upload file attachments for a message (images, audio, etc.).
    Accepts JSON: { conversation_id, attachments: [{ content: "data:...;base64,...", name }] }
    Returns: { attachments: [{ id, url }] }
    Files expire after 30 days.
    """
    if request.user is None:
        return JsonResponse({"error": "Authentication required"}, status=401)

    try:
        upload_payload = json.loads(request.body) if request.body else {}
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    conversation_id = upload_payload.get("conversation_id")
    attachments_data = upload_payload.get("attachments", [])

    if not conversation_id:
        return JsonResponse({"error": "conversation_id is required"}, status=400)
    if not attachments_data or not isinstance(attachments_data, list):
        return JsonResponse({"error": "attachments must be a non-empty list"}, status=400)

    conv, err = _get_conversation_for_user(request, conversation_id)
    if err:
        return err

    uploaded_attachments, resp_err = _create_attachments_from_data_urls(
        request, conv, request.user, attachments_data
    )
    if resp_err is not None:
        return resp_err
    return JsonResponse({"attachments": uploaded_attachments})

@csrf_exempt
@token_required
def link_message_attachment(request):
    """
    Create a reference attachment (no file upload).

    Accepts JSON:
      { conversation_id, kind: "rag_document"|"website", rag_document_id?, url? }

    Returns:
      { attachment: { id } }
    """
    if request.user is None:
        return JsonResponse({"error": "Authentication required"}, status=401)

    try:
        link_payload = json.loads(request.body) if request.body else {}
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    conversation_id = link_payload.get("conversation_id")
    kind = link_payload.get("kind")
    if not conversation_id:
        return JsonResponse({"error": "conversation_id is required"}, status=400)
    if kind not in ("rag_document", "website", "file"):
        return JsonResponse(
            {"error": "kind must be one of: rag_document, website, file"},
            status=400,
        )

    conv, err = _get_conversation_for_user(request, conversation_id)
    if err:
        return err

    if kind == "file":
        from django.core.files.base import ContentFile

        from api.messaging.attachment_access import user_can_access_attachment
        from api.messaging.models import attachment_display_name

        raw_id = link_payload.get("attachment_id")
        try:
            source = MessageAttachment.objects.get(pk=raw_id)
        except (MessageAttachment.DoesNotExist, ValueError, TypeError):
            return JsonResponse({"error": "Attachment not found"}, status=404)
        if not user_can_access_attachment(source, user=request.user):
            return JsonResponse({"error": "Attachment not accessible"}, status=403)
        if source.kind != "file" or not source.file:
            return JsonResponse({"error": "Only file attachments can be linked"}, status=400)
        display_name = attachment_display_name(source)
        with source.file.open("rb") as handle:
            raw = handle.read()
        clone = MessageAttachment(
            conversation=conv,
            user=request.user,
            kind="file",
            content_type=source.content_type or "",
            metadata={"name": display_name} if display_name else {},
        )
        clone.file.save(display_name or "file", ContentFile(raw), save=False)
        clone.save()
        from api.compliance.folio import ingest_compliance_attachment

        ingest_compliance_attachment(clone, actor=request.user)
        return JsonResponse({"attachment": {"id": str(clone.id)}})

    if kind == "rag_document":
        rag_document_id = link_payload.get("rag_document_id") or link_payload.get("document_id")
        if rag_document_id is None:
            return JsonResponse({"error": "rag_document_id is required"}, status=400)
        try:
            from api.rag.models import Document

            doc = Document.objects.select_related("collection").get(id=int(rag_document_id))
        except Exception:
            return JsonResponse({"error": "RAG document not found"}, status=404)

        from api.rag.access import user_can_access_document

        if not user_can_access_document(request.user, doc):
            return JsonResponse({"error": "RAG document not accessible"}, status=403)

        attachment = MessageAttachment.objects.create(
            conversation=conv,
            user=request.user,
            kind="rag_document",
            rag_document=doc,
            content_type="application/rag_document",
            expires_at=None,
        )
        return JsonResponse({"attachment": {"id": str(attachment.id)}})

    url = link_payload.get("url")
    if not url:
        return JsonResponse({"error": "url is required"}, status=400)

    snapshot_content = None
    snapshot_title = None
    snapshot_source_url = url
    try:
        from firecrawl import Firecrawl
        from django.conf import settings

        if not getattr(settings, "FIRECRAWL_API_KEY", None):
            raise RuntimeError("FIRECRAWL_API_KEY is not configured")
        firecrawl = Firecrawl(api_key=settings.FIRECRAWL_API_KEY)
        scrape = firecrawl.scrape(url, formats=["markdown"])

        if isinstance(scrape, dict):
            snapshot_content = (
                scrape.get("markdown")
                or (scrape.get("data") or {}).get("markdown")
            )
            meta = scrape.get("metadata") or (scrape.get("data") or {}).get("metadata") or {}
            snapshot_title = meta.get("title")
            snapshot_source_url = meta.get("sourceURL") or meta.get("source_url") or url
        else:
            snapshot_content = getattr(scrape, "markdown", None)
            meta = getattr(scrape, "metadata", None) or {}
            if isinstance(meta, dict):
                snapshot_title = meta.get("title")
                snapshot_source_url = meta.get("sourceURL") or meta.get("source_url") or url
    except Exception:
        snapshot_content = None

    attachment = MessageAttachment.objects.create(
        conversation=conv,
        user=request.user,
        kind="website",
        url=url,
        content_type="text/html",
        expires_at=None,
        metadata={
            "content": snapshot_content,
            "title": snapshot_title,
            "source_url": snapshot_source_url,
            "fetched_at": timezone.now().isoformat(),
            "provider": "firecrawl",
        },
    )
    return JsonResponse(
        {
            "attachment": {
                "id": str(attachment.id),
                "url": url,
                "title": snapshot_title,
            }
        }
    )

@csrf_exempt
def get_suggestion(request):
    suggestion_payload = json.loads(request.body)
    suggestion = complete_message(suggestion_payload.get("input"))
    return JsonResponse({"suggestion": suggestion})

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="post")
class SharedConversationView(View):
    def get(self, request, share_id):
        try:
            shared_conversation = SharedConversation.objects.get(
                id=share_id, valid_until__gt=timezone.now()
            )
        except SharedConversation.DoesNotExist:
            return JsonResponse(
                {"message": "Share not found", "status": 404}, status=404
            )

        serialized_conversation = SharedConversationSerializer(shared_conversation, context={'request': request}).data
        return JsonResponse(serialized_conversation, safe=False)

    def post(self, request, *args, **kwargs):
        share_payload = json.loads(request.body)
        conversation_id = share_payload.get("conversation")
        valid_until = share_payload.get("valid_until", None)

        print(conversation_id, valid_until, "CONVERSATION ID AND VALID UNTIL")
        if not conversation_id:
            return JsonResponse(
                {"message": "conversation is required", "status": 400}, status=400
            )

        try:
            conversation = Conversation.objects.get(
                id=conversation_id, user=request.user
            )
        except Conversation.DoesNotExist:
            return JsonResponse(
                {"message": "Conversation not found", "status": 404}, status=404
            )

        if not valid_until:
            valid_until = timezone.now() + timedelta(days=30)
        shared_conversation = SharedConversation.objects.create(
            conversation=conversation, user=request.user, valid_until=valid_until
        )

        return JsonResponse(
            {"status": "created", "id": shared_conversation.id}, status=201
        )

@method_decorator(csrf_exempt, name="dispatch")
class ChatWidgetConfigView(View):
    def get(self, request, token):
        try:
            widget = ChatWidget.objects.get(token=token, enabled=True)
        except ChatWidget.DoesNotExist:
            return JsonResponse(
                {"error": "Widget not found or disabled", "status": 404}, status=404
            )

        serializer = ChatWidgetConfigSerializer(widget)
        return JsonResponse(serializer.data, safe=False)

@method_decorator(csrf_exempt, name="dispatch")
class ChatWidgetSessionView(View):
    def get(self, request, token):
        rate_limit_resp = _rate_limit_widget_request(
            request=request,
            scope_key=f"session:{token}",
            limit=120,
            window_seconds=60,
        )
        if rate_limit_resp:
            return rate_limit_resp

        try:
            widget = ChatWidget.objects.get(token=token, enabled=True)
        except ChatWidget.DoesNotExist:
            return JsonResponse(
                {"error": "Widget not found or disabled", "status": 404}, status=404
            )

        visitor_id = (request.GET.get("visitor_id") or "").strip()
        if not visitor_id:
            visitor_id = uuid.uuid4().hex
        visitor_id = visitor_id[:64]

        now = timezone.now()
        expires_at = now + timedelta(days=30)
        defaults = {
            "origin": (request.headers.get("Origin") or "")[:255],
            "user_agent": request.headers.get("User-Agent") or "",
            "expires_at": expires_at,
        }
        session, _ = WidgetVisitorSession.objects.get_or_create(
            widget=widget,
            visitor_id=visitor_id,
            defaults=defaults,
        )
        if session.is_blocked:
            return JsonResponse({"error": "Widget session blocked"}, status=403)

        session.expires_at = expires_at
        session.origin = defaults["origin"]
        session.user_agent = defaults["user_agent"]
        session.save(update_fields=["expires_at", "origin", "user_agent", "last_seen_at"])

        auth_token = create_widget_session_token(
            widget_token=widget.token,
            session_id=str(session.id),
            visitor_id=session.visitor_id,
        )

        return JsonResponse(
            {
                "token": auth_token,
                "token_type": "WidgetSession",
                "visitor_id": session.visitor_id,
                "session_id": str(session.id),
                "expires_at": session.expires_at.isoformat(),
            },
            safe=False,
        )

def _get_widget_organization(widget):
    owner = getattr(widget, "created_by", None)
    if not owner:
        return None
    owned_org = Organization.objects.filter(owner=owner).first()
    if owned_org:
        return owned_org
    if hasattr(owner, "profile") and owner.profile.organization:
        return owner.profile.organization
    return None

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(widget_session_required, name="dispatch")
class ChatWidgetConversationView(View):
    def post(self, request, token):
        rate_limit_resp = _rate_limit_widget_request(
            request=request,
            scope_key=f"conversation:{token}",
            limit=30,
            window_seconds=60,
        )
        if rate_limit_resp:
            return rate_limit_resp

        if request.widget.token != token:
            return JsonResponse({"error": "Widget token mismatch"}, status=403)

        session = request.widget_visitor_session
        existing_conversation = Conversation.objects.filter(
            widget_visitor_session=session,
            messages__isnull=True,
            status__in=["active", "inactive"],
        ).first()
        if existing_conversation:
            conversation_data = BigConversationSerializer(
                existing_conversation, context={"request": request}
            ).data
            return JsonResponse(conversation_data, status=200)

        conversation = Conversation.objects.create(
            user=None,
            organization=_get_widget_organization(request.widget),
            chat_widget=request.widget,
            widget_visitor_session=session,
        )
        conversation_data = BigConversationSerializer(conversation, context={"request": request}).data
        return JsonResponse(conversation_data, status=201)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(widget_session_required, name="dispatch")
class ChatWidgetAgentTaskView(View):
    def post(self, request, token):
        rate_limit_resp = _rate_limit_widget_request(
            request=request,
            scope_key=f"agent-task:{token}",
            limit=20,
            window_seconds=60,
        )
        if rate_limit_resp:
            return rate_limit_resp

        if request.widget.token != token:
            return JsonResponse({"error": "Widget token mismatch"}, status=403)

        try:
            agent_task_payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON body"}, status=400)

        conversation_id = agent_task_payload.get("conversation_id")
        user_inputs = agent_task_payload.get("user_inputs")
        if not conversation_id or not isinstance(user_inputs, list) or not user_inputs:
            return JsonResponse(
                {
                    "error": "conversation_id and user_inputs (non-empty list) are required"
                },
                status=400,
            )

        try:
            conversation = Conversation.objects.get(
                id=conversation_id,
                chat_widget=request.widget,
                widget_visitor_session=request.widget_visitor_session,
            )
        except Conversation.DoesNotExist:
            return JsonResponse({"error": "Conversation not found"}, status=404)

        allow_vis_att = _widget_allow_visitor_attachments(request.widget)
        for item in user_inputs:
            if isinstance(item, dict) and item.get("type") == "input_attachment":
                if not allow_vis_att:
                    return JsonResponse(
                        {
                            "error": "Visitor attachments are disabled for this widget",
                        },
                        status=403,
                    )

        client_datetime = agent_task_payload.get("client_datetime")
        if client_datetime is not None and not isinstance(client_datetime, dict):
            return JsonResponse(
                {"error": "client_datetime must be an object when provided"},
                status=400,
            )

        if not request.widget.agent:
            return JsonResponse({"error": "Widget has no configured agent"}, status=400)

        active_takeover = get_active_takeover(conversation)
        if active_takeover:
            handle_inbound_during_takeover(
                conversation,
                active_takeover,
                user_inputs,
            )
            return JsonResponse(
                {"status": "accepted", "takeover": True, "agent_skipped": True},
                status=202,
            )

        available_tools = set(list_available_tools())
        configured_tools = []
        for capability in request.widget.capabilities or []:
            if not isinstance(capability, dict):
                continue
            if capability.get("type") != "internal_tool":
                continue
            if not capability.get("enabled", False):
                continue
            name = capability.get("name")
            if isinstance(name, str):
                name = canonical_tool_name(name)
            if isinstance(name, str) and name in available_tools:
                configured_tools.append(name)

        tool_names = resolve_allowed_tools(configured_tools, user=None)

        from api.messaging.schemas import metadata_payload_for_related_agents

        conversation.metadata = metadata_payload_for_related_agents(
            [request.widget.agent_id]
        )
        conversation.save(update_fields=["metadata", "updated_at"])

        from api.messaging.tasks import widget_conversation_agent_task
        from api.ai_layers.agent_task_helpers import mark_agent_task_active

        mark_agent_task_active(str(conversation.id))
        task = widget_conversation_agent_task.delay(
            conversation_id=str(conversation.id),
            user_inputs=user_inputs,
            tool_names=tool_names,
            agent_slug=request.widget.agent.slug,
            widget_token=request.widget.token,
            widget_session_id=str(request.widget_visitor_session.id),
            regenerate_message_id=agent_task_payload.get("regenerate_message_id"),
            client_datetime=client_datetime,
        )
        return JsonResponse({"task_id": task.id, "status": "accepted"}, status=202)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(widget_session_required, name="dispatch")
class ChatWidgetAttachmentsUploadView(View):
    """Upload visitor attachments using WidgetSession auth (data URLs)."""

    def post(self, request, token):
        rate_limit_resp = _rate_limit_widget_request(
            request=request,
            scope_key=f"attachments:{token}",
            limit=30,
            window_seconds=60,
        )
        if rate_limit_resp:
            return rate_limit_resp

        if request.widget.token != token:
            return JsonResponse({"error": "Widget token mismatch"}, status=403)

        if not _widget_allow_visitor_attachments(request.widget):
            return JsonResponse(
                {"error": "Visitor attachments are disabled for this widget"},
                status=403,
            )

        try:
            attachments_payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON body"}, status=400)

        conversation_id = attachments_payload.get("conversation_id")
        attachments_data = attachments_payload.get("attachments", [])
        if not conversation_id:
            return JsonResponse({"error": "conversation_id is required"}, status=400)

        try:
            conversation = Conversation.objects.get(
                id=conversation_id,
                chat_widget=request.widget,
                widget_visitor_session=request.widget_visitor_session,
            )
        except Conversation.DoesNotExist:
            return JsonResponse({"error": "Conversation not found"}, status=404)

        uploaded_attachments, resp_err = _create_attachments_from_data_urls(
            request, conversation, None, attachments_data
        )
        if resp_err is not None:
            return resp_err
        return JsonResponse({"attachments": uploaded_attachments})

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(widget_session_required, name="dispatch")
class ChatWidgetSocketAuthView(View):
    def get(self, request, token):
        if request.widget.token != token:
            return JsonResponse({"error": "Widget token mismatch"}, status=403)
        return JsonResponse(
            {
                "route_key": f"widget_session:{request.widget_visitor_session.id}",
                "session_id": str(request.widget_visitor_session.id),
            },
            status=200,
        )

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(widget_session_required, name="dispatch")
class ChatWidgetConversationsListView(View):
    def get(self, request, token):
        if request.widget.token != token:
            return JsonResponse({"error": "Widget token mismatch"}, status=403)

        session = request.widget_visitor_session
        conversations = (
            Conversation.objects
            .filter(widget_visitor_session=session, status__in=["active", "inactive"])
            .annotate(msg_count=Count("messages"))
            .filter(msg_count__gt=0)
            .order_by("-created_at")
        )
        conversations_data = WidgetConversationSummarySerializer(conversations, many=True).data
        return JsonResponse({"conversations": list(conversations_data)}, status=200)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(widget_session_required, name="dispatch")
class ChatWidgetConversationDetailView(View):
    def get(self, request, token, conversation_id):
        if request.widget.token != token:
            return JsonResponse({"error": "Widget token mismatch"}, status=403)
        try:
            conv = Conversation.objects.get(
                id=conversation_id,
                widget_visitor_session=request.widget_visitor_session,
                status__in=["active", "inactive"],
            )
        except Conversation.DoesNotExist:
            return JsonResponse({"error": "Conversation not found"}, status=404)
        conversation_data = BigConversationSerializer(conv, context={"request": request}).data
        return JsonResponse(conversation_data, status=200)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ChatWidgetView(View):
    """View para gestionar Chat Widgets (CRUD)."""
    
    def _get_user_organization(self, user):
        """Get user's organization (owner or member)."""
        if not user:
            return None
        owned_org = Organization.objects.filter(owner=user).first()
        if owned_org:
            return owned_org
        if hasattr(user, 'profile') and user.profile.organization:
            return user.profile.organization
        return None

    def _check_permission(self, user, organization):
        """Check if user has permission to manage chat widgets."""
        if not organization:
            raise PermissionDenied("User has no organization.")
        enabled, _ = FeatureFlagService.is_feature_enabled(
            "chat-widgets-management", organization=organization, user=user
        )
        if not enabled:
            raise PermissionDenied("You are not allowed to manage chat widgets. The 'chat-widgets-management' feature flag is not enabled for your organization.")

    def _get_user_agents(self, user):
        """Get agents that belong to the user or their organization."""
        from api.ai_layers.access import accessible_agents_qs

        return accessible_agents_qs(user)
    
    def get(self, request, *args, **kwargs):
        """Get all widgets for user or a single widget by ID."""
        user = request.user
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        widget_id = kwargs.get("id")
        
        if widget_id:
            try:
                widget = ChatWidget.objects.get(id=widget_id, created_by=user)
                serializer = ChatWidgetSerializer(widget, context={'request': request})
                return JsonResponse(serializer.data, safe=False)
            except ChatWidget.DoesNotExist:
                return JsonResponse(
                    {"message": "Widget not found", "status": 404}, status=404
                )
        else:
            widgets = ChatWidget.objects.filter(created_by=user).order_by("-created_at")
            serializer = ChatWidgetSerializer(widgets, many=True, context={'request': request})
            return JsonResponse(serializer.data, safe=False)
    
    def post(self, request, *args, **kwargs):
        """Create a new widget."""
        user = request.user
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        
        try:
            widget_payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse(
                {"message": "Invalid JSON", "status": 400}, status=400
            )

        agent_id = widget_payload.get("agent_id")
        if agent_id:
            user_agents = self._get_user_agents(user)
            if not user_agents.filter(id=agent_id).exists():
                return JsonResponse(
                    {"message": "Agent not found or not accessible", "status": 403},
                    status=403
                )

        serializer = ChatWidgetSerializer(data=widget_payload, context={'request': request})
        if serializer.is_valid():
            serializer.save(created_by=user)
            return JsonResponse(serializer.data, status=201)
        else:
            return JsonResponse(
                {"message": "Validation error", "errors": serializer.errors, "status": 400},
                status=400
            )
    
    def put(self, request, *args, **kwargs):
        """Update an existing widget."""
        user = request.user
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        widget_id = kwargs.get("id")
        
        if not widget_id:
            return JsonResponse(
                {"message": "Widget ID is required", "status": 400}, status=400
            )
        
        try:
            widget = ChatWidget.objects.get(id=widget_id, created_by=user)
        except ChatWidget.DoesNotExist:
            return JsonResponse(
                {"message": "Widget not found", "status": 404}, status=404
            )
        
        try:
            widget_payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse(
                {"message": "Invalid JSON", "status": 400}, status=400
            )

        agent_id = widget_payload.get("agent_id")
        if agent_id:
            user_agents = self._get_user_agents(user)
            if not user_agents.filter(id=agent_id).exists():
                return JsonResponse(
                    {"message": "Agent not found or not accessible", "status": 403},
                    status=403
                )

        serializer = ChatWidgetSerializer(widget, data=widget_payload, partial=True, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return JsonResponse(serializer.data, safe=False)
        else:
            return JsonResponse(
                {"message": "Validation error", "errors": serializer.errors, "status": 400},
                status=400
            )
    
    def delete(self, request, *args, **kwargs):
        """Delete a widget."""
        user = request.user
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        widget_id = kwargs.get("id")
        
        if not widget_id:
            return JsonResponse(
                {"message": "Widget ID is required", "status": 400}, status=400
            )
        
        try:
            widget = ChatWidget.objects.get(id=widget_id, created_by=user)
            widget.delete()
            return JsonResponse(
                {"message": "Widget deleted successfully", "status": 200},
                status=200
            )
        except ChatWidget.DoesNotExist:
            return JsonResponse(
                {"message": "Widget not found", "status": 404}, status=404
            )

WIDGET_AVATAR_MAX_BYTES = 2 * 1024 * 1024
WIDGET_AVATAR_ALLOWED_CONTENT_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
}
WIDGET_AVATAR_ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "gif"}

def _validate_widget_avatar_file(uploaded_file):
    if not uploaded_file:
        return "avatar file is required"
    size = getattr(uploaded_file, "size", None)
    if size is not None and size > WIDGET_AVATAR_MAX_BYTES:
        return "avatar file must be 2 MB or smaller"
    content_type = (getattr(uploaded_file, "content_type", None) or "").lower()
    if content_type and content_type not in WIDGET_AVATAR_ALLOWED_CONTENT_TYPES:
        return "avatar must be a JPEG, PNG, WebP, or GIF image"
    name = getattr(uploaded_file, "name", "") or ""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext and ext not in WIDGET_AVATAR_ALLOWED_EXTENSIONS:
        return "avatar must be a JPEG, PNG, WebP, or GIF image"
    return None

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ChatWidgetAvatarView(ChatWidgetView):
    """Upload or remove the stored avatar image for a chat widget."""

    def _get_owned_widget(self, request, widget_id):
        if not widget_id:
            return None, JsonResponse(
                {"message": "Widget ID is required", "status": 400}, status=400
            )
        try:
            return (
                ChatWidget.objects.get(id=widget_id, created_by=request.user),
                None,
            )
        except ChatWidget.DoesNotExist:
            return None, JsonResponse(
                {"message": "Widget not found", "status": 404}, status=404
            )

    def post(self, request, *args, **kwargs):
        user = request.user
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        widget_id = kwargs.get("id")
        widget, error_response = self._get_owned_widget(request, widget_id)
        if error_response:
            return error_response

        avatar_file = request.FILES.get("avatar")
        validation_error = _validate_widget_avatar_file(avatar_file)
        if validation_error:
            return JsonResponse(
                {"message": validation_error, "status": 400},
                status=400,
            )

        clear_widget_uploaded_avatar(widget)
        widget.avatar = avatar_file
        widget.avatar_image = ""
        widget.save(update_fields=["avatar", "avatar_image", "updated_at"])

        serializer = ChatWidgetSerializer(widget, context={"request": request})
        return JsonResponse(serializer.data, status=200)

    def delete(self, request, *args, **kwargs):
        user = request.user
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        widget_id = kwargs.get("id")
        widget, error_response = self._get_owned_widget(request, widget_id)
        if error_response:
            return error_response

        clear_widget_uploaded_avatar(widget)
        widget.avatar_image = ""
        widget.save(update_fields=["avatar", "avatar_image", "updated_at"])

        serializer = ChatWidgetSerializer(widget, context={"request": request})
        return JsonResponse(serializer.data, status=200)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ConversationAlertView(View):
    def _get_user_organizations(self, user):
        """Get all organizations where user is owner or member."""
        owned_orgs = Organization.objects.filter(owner=user)
        member_orgs = Organization.objects.none()
        if hasattr(user, 'profile') and user.profile.organization:
            member_orgs = Organization.objects.filter(id=user.profile.organization.id)
        return (owned_orgs | member_orgs).distinct()
    
    def get(self, request, *args, **kwargs):
        user = request.user
        alert_id = kwargs.get("id")
        deny = _deny_unless_can_view_alerts(user)
        if deny:
            return deny

        user_organizations = self._get_user_organizations(user)
        
        if alert_id:
            try:
                alert = ConversationAlert.objects.get(
                    id=alert_id,
                    alert_rule__organization__in=user_organizations
                )
                serializer = ConversationAlertSerializer(alert, context={'request': request})
                return JsonResponse(serializer.data, safe=False)
            except ConversationAlert.DoesNotExist:
                return JsonResponse(
                    {"message": "Alert not found", "status": 404}, status=404
                )
        else:
            status_filter = request.GET.get("status", "all")
            
            alerts = ConversationAlert.objects.filter(
                alert_rule__organization__in=user_organizations
            )
            
            if status_filter != "all":
                alerts = alerts.filter(status=status_filter.upper())
            
            alerts = alerts.order_by("-created_at")
            serializer = ConversationAlertSerializer(alerts, many=True, context={'request': request})
            return JsonResponse(serializer.data, safe=False)

    def put(self, request, *args, **kwargs):
        user = request.user
        alert_id = kwargs.get("id")
        deny = _deny_unless_can_view_alerts(user)
        if deny:
            return deny
        alert_update_payload = json.loads(request.body)

        if not alert_id:
            return JsonResponse(
                {"message": "Alert ID is required", "status": 400}, status=400
            )

        user_organizations = self._get_user_organizations(user)

        try:
            alert = ConversationAlert.objects.get(
                id=alert_id,
                alert_rule__organization__in=user_organizations
            )
        except ConversationAlert.DoesNotExist:
            return JsonResponse(
                {"message": "Alert not found", "status": 404}, status=404
            )

        new_status = alert_update_payload.get("status")
        if new_status:
            if new_status.upper() not in ["PENDING", "NOTIFIED", "RESOLVED", "DISMISSED"]:
                return JsonResponse(
                    {"message": "Invalid status", "status": 400}, status=400
                )
            alert.status = new_status.upper()
            
            if new_status.upper() == "RESOLVED":
                alert.resolved_by = user
                alert.dismissed_by = None
            elif new_status.upper() == "DISMISSED":
                alert.dismissed_by = user
                alert.resolved_by = None
            
            alert.save()
        
        serializer = ConversationAlertSerializer(alert, context={'request': request})
        return JsonResponse(serializer.data, safe=False)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ConversationAlertStatsView(View):
    def get(self, request):
        user = request.user
        deny = _deny_unless_can_view_alerts(user)
        if deny:
            return deny

        owned_orgs = Organization.objects.filter(owner=user)
        member_orgs = Organization.objects.none()
        if hasattr(user, 'profile') and user.profile.organization:
            member_orgs = Organization.objects.filter(id=user.profile.organization.id)
        user_organizations = (owned_orgs | member_orgs).distinct()
        
        alerts = ConversationAlert.objects.filter(
            alert_rule__organization__in=user_organizations
        )
        
        stats = {
            "total": alerts.count(),
            "pending": alerts.filter(status="PENDING").count(),
            "notified": alerts.filter(status="NOTIFIED").count(),
            "resolved": alerts.filter(status="RESOLVED").count(),
            "dismissed": alerts.filter(status="DISMISSED").count(),
        }
        
        return JsonResponse(stats, safe=False)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ConversationAlertRuleView(View):
    """View para gestionar Alert Rules (CRUD) con verificación de feature flag."""
    
    def _get_user_organization(self, user):
        """Get user's organization (owner or member)."""
        if not user:
            return None
        
        owned_org = Organization.objects.filter(owner=user).first()
        if owned_org:
            return owned_org
        
        if hasattr(user, 'profile') and user.profile.organization:
            return user.profile.organization
        
        return None
    
    def _check_permission(self, user, organization):
        """Check if user has permission to manage alert rules."""
        if not organization:
            raise PermissionDenied("User has no organization.")
        
        enabled, _ = FeatureFlagService.is_feature_enabled(
            "alert-rules-manager", organization=organization, user=user
        )
        if not enabled:
            raise PermissionDenied("You are not allowed to manage alert rules. The 'alert-rules-manager' feature flag is not enabled for your organization.")
    
    def get(self, request, *args, **kwargs):
        """Get all alert rules for user's organization."""
        user = request.user
        rule_id = kwargs.get("id")
        
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        
        if rule_id:
            try:
                rule = ConversationAlertRule.objects.get(
                    id=rule_id,
                    organization=organization
                )
                serializer = ConversationAlertRuleSerializer(rule)
                return JsonResponse(serializer.data, safe=False)
            except ConversationAlertRule.DoesNotExist:
                return JsonResponse(
                    {"message": "Alert rule not found", "status": 404}, 
                    status=404
                )
        else:
            rules = ConversationAlertRule.objects.filter(
                organization=organization
            ).order_by("-created_at")
            serializer = ConversationAlertRuleSerializer(rules, many=True)
            return JsonResponse(serializer.data, safe=False)
    
    def post(self, request, *args, **kwargs):
        """Create a new alert rule."""
        user = request.user
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        
        try:
            alert_rule_payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse(
                {"message": "Invalid JSON", "status": 400},
                status=400
            )

        serializer = ConversationAlertRuleSerializer(data=alert_rule_payload)
        if serializer.is_valid():
            serializer.save(organization=organization, created_by=user)
            FeatureFlagService.ensure_feature_enabled("conversation-analysis", organization)
            return JsonResponse(serializer.data, status=201)
        else:
            return JsonResponse(
                {"message": "Validation error", "errors": serializer.errors, "status": 400},
                status=400
            )
    
    def put(self, request, *args, **kwargs):
        """Update an existing alert rule."""
        user = request.user
        rule_id = kwargs.get("id")
        
        if not rule_id:
            return JsonResponse(
                {"message": "Alert rule ID is required", "status": 400}, 
                status=400
            )
        
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        
        try:
            rule = ConversationAlertRule.objects.get(
                id=rule_id,
                organization=organization
            )
        except ConversationAlertRule.DoesNotExist:
            return JsonResponse(
                {"message": "Alert rule not found", "status": 404}, 
                status=404
            )
        
        try:
            alert_rule_payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse(
                {"message": "Invalid JSON", "status": 400},
                status=400
            )

        alert_rule_payload.pop("organization", None)
        alert_rule_payload.pop("created_by", None)

        serializer = ConversationAlertRuleSerializer(rule, data=alert_rule_payload, partial=True)
        if serializer.is_valid():
            serializer.save()
            return JsonResponse(serializer.data, safe=False)
        else:
            return JsonResponse(
                {"message": "Validation error", "errors": serializer.errors, "status": 400},
                status=400
            )
    
    def delete(self, request, *args, **kwargs):
        """Delete an alert rule."""
        user = request.user
        rule_id = kwargs.get("id")
        
        if not rule_id:
            return JsonResponse(
                {"message": "Alert rule ID is required", "status": 400}, 
                status=400
            )
        
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        
        try:
            rule = ConversationAlertRule.objects.get(
                id=rule_id,
                organization=organization
            )
            rule.delete()
            return JsonResponse(
                {"message": "Alert rule deleted successfully", "status": 200},
                status=200
            )
        except ConversationAlertRule.DoesNotExist:
            return JsonResponse(
                {"message": "Alert rule not found", "status": 404}, 
                status=404
            )
@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class TagView(View):
    """View para gestionar Tags (CRUD) con verificación de feature flag."""
    
    def _get_user_organization(self, user):
        """Get user's organization (owner or member)."""
        if not user:
            return None
        
        owned_org = Organization.objects.filter(owner=user).first()
        if owned_org:
            return owned_org
        
        if hasattr(user, 'profile') and user.profile.organization:
            return user.profile.organization
        
        return None
    
    def _check_permission(self, user, organization):
        """Check if user has permission to manage tags."""
        if not organization:
            raise PermissionDenied("User has no organization.")
        
        enabled, _ = FeatureFlagService.is_feature_enabled(
            "tags-management", organization=organization, user=user
        )
        if not enabled:
            raise PermissionDenied("You are not allowed to manage tags. The 'tags-management' feature flag is not enabled for your organization.")
    
    def get(self, request, *args, **kwargs):
        """Get all tags for user's organization."""
        user = request.user
        tag_id = kwargs.get("id")
        
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        
        if tag_id:
            try:
                tag = Tag.objects.get(
                    id=tag_id,
                    organization=organization
                )
            except Tag.DoesNotExist:
                return JsonResponse(
                    {"message": "Tag not found", "status": 404}, 
                    status=404
                )
            if request.GET.get("content"):
                return self._content_payload(request.user, organization, int(tag_id))
            serializer = TagSerializer(tag)
            return JsonResponse(serializer.data, safe=False)
        else:
            tags = Tag.objects.filter(
                organization=organization
            ).order_by("title")
            serializer = TagSerializer(tags, many=True)
            return JsonResponse(serializer.data, safe=False)
    
    def post(self, request, *args, **kwargs):
        """Create a new tag."""
        user = request.user
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        
        try:
            tag_payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse(
                {"message": "Invalid JSON", "status": 400},
                status=400
            )

        serializer = TagSerializer(data=tag_payload)
        if serializer.is_valid():
            serializer.save(organization=organization)
            FeatureFlagService.ensure_feature_enabled("conversation-analysis", organization)
            return JsonResponse(serializer.data, status=201)
        else:
            return JsonResponse(
                {"message": "Validation error", "errors": serializer.errors, "status": 400},
                status=400
            )
    
    def put(self, request, *args, **kwargs):
        """Update an existing tag."""
        user = request.user
        tag_id = kwargs.get("id")
        
        if not tag_id:
            return JsonResponse(
                {"message": "Tag ID is required", "status": 400}, 
                status=400
            )
        
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        
        try:
            tag = Tag.objects.get(
                id=tag_id,
                organization=organization
            )
        except Tag.DoesNotExist:
            return JsonResponse(
                {"message": "Tag not found", "status": 404}, 
                status=404
            )
        
        try:
            tag_payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse(
                {"message": "Invalid JSON", "status": 400},
                status=400
            )

        tag_payload.pop("organization", None)

        serializer = TagSerializer(tag, data=tag_payload, partial=True)
        if serializer.is_valid():
            serializer.save()
            return JsonResponse(serializer.data, safe=False)
        else:
            return JsonResponse(
                {"message": "Validation error", "errors": serializer.errors, "status": 400},
                status=400
            )
    
    def delete(self, request, *args, **kwargs):
        """Delete a tag."""
        user = request.user
        tag_id = kwargs.get("id")
        
        if not tag_id:
            return JsonResponse(
                {"message": "Tag ID is required", "status": 400}, 
                status=400
            )
        
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        
        try:
            tag = Tag.objects.get(
                id=tag_id,
                organization=organization
            )
            tag.delete()
            return JsonResponse(
                {"message": "Tag deleted successfully", "status": 200},
                status=200
            )
        except Tag.DoesNotExist:
            return JsonResponse(
                {"message": "Tag not found", "status": 404}, 
                status=404
            )

    def _content_payload(self, user, organization, tag_id: int):
        from api.ai_layers.tools.get_tag_context import (
            _annotated_tag_qs,
            _rows_to_items,
            _tagged_documents,
            _tagged_gallery,
        )
        from api.messaging.conversation_access import user_accessible_conversations_q

        has_org_access, _ = FeatureFlagService.is_feature_enabled(
            "conversations-dashboard",
            organization=organization,
            user=user,
        )
        if has_org_access:
            conv_base = Conversation.objects.filter(
                organization_conversations_q(organization.id)
            )
        else:
            conv_base = Conversation.objects.filter(
                user_accessible_conversations_q(
                    user_id=user.id,
                    organization_id=organization.id,
                    has_organization_conversations_access=False,
                )
            )
        conversations = _rows_to_items(
            _annotated_tag_qs(
                base=conv_base,
                tag_id=int(tag_id),
                current_conversation_id=uuid.UUID(int=0),
            )
        )
        documents = _tagged_documents(user=user, tag_id=int(tag_id))
        gallery = _tagged_gallery(
            user=user,
            tag_id=int(tag_id),
            skip_document_ids={d.id for d in documents},
        )
        return JsonResponse(
            {
                "conversations": [c.model_dump() for c in conversations],
                "documents": [d.model_dump() for d in documents],
                "gallery": [g.model_dump() for g in gallery],
            }
        )

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class TagContentView(TagView):
    def get(self, request, *args, **kwargs):
        user = request.user
        tag_id = kwargs.get("id")
        organization = self._get_user_organization(user)
        self._check_permission(user, organization)
        if not tag_id:
            return JsonResponse(
                {"message": "Tag ID is required", "status": 400},
                status=400,
            )
        if not Tag.objects.filter(id=tag_id, organization=organization).exists():
            return JsonResponse(
                {"message": "Tag not found", "status": 404},
                status=404,
            )
        return self._content_payload(user, organization, int(tag_id))

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ConversationTakeoverView(View):
    """Start or release human takeover on a conversation."""

    def post(self, request, id):
        deny = _deny_unless_can_replace_agent(request)
        if deny:
            return deny

        conversation, err = _get_conversation_for_user(request, id)
        if err:
            return err

        if not _conversation_eligible_for_takeover(conversation, request.user):
            return JsonResponse(
                {
                    "message": "This conversation cannot be taken over.",
                    "status": 400,
                },
                status=400,
            )

        try:
            start_takeover(conversation, request.user)
        except ValueError as exc:
            if str(exc) == "takeover_already_active":
                return JsonResponse(
                    {
                        "message": "Another operator already has this conversation.",
                        "status": 409,
                    },
                    status=409,
                )
            raise

        conversation.refresh_from_db()
        conversation_data = BigConversationSerializer(
            conversation, context={"request": request}
        ).data
        return JsonResponse(conversation_data, status=200)

    def delete(self, request, id):
        deny = _deny_unless_can_replace_agent(request)
        if deny:
            return deny

        conversation, err = _get_conversation_for_user(request, id)
        if err:
            return err

        takeover = get_active_takeover(conversation)
        if not takeover:
            return JsonResponse(
                {"message": "No active takeover on this conversation.", "status": 404},
                status=404,
            )
        if takeover.user_id != request.user.id:
            return JsonResponse(
                {
                    "message": "Only the active operator can release this takeover.",
                    "status": 403,
                },
                status=403,
            )

        release_takeover(takeover, ended_reason="manual_release")
        conversation.refresh_from_db()
        conversation_data = BigConversationSerializer(
            conversation, context={"request": request}
        ).data
        return JsonResponse(conversation_data, status=200)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ConversationHumanMessageView(View):
    """Send a direct human reply while takeover is active (widget / WhatsApp)."""

    def post(self, request, id):
        deny = _deny_unless_can_replace_agent(request)
        if deny:
            return deny

        conversation, err = _get_conversation_for_user(request, id)
        if err:
            return err

        takeover = get_active_takeover(conversation)
        if not takeover:
            return JsonResponse(
                {"message": "No active takeover on this conversation.", "status": 403},
                status=403,
            )
        if takeover.user_id != request.user.id:
            return JsonResponse(
                {
                    "message": "Only the active operator can send messages.",
                    "status": 403,
                },
                status=403,
            )

        try:
            body = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({"message": "Invalid JSON", "status": 400}, status=400)

        message_text = str(body.get("message") or "").strip()
        attachment_ids = body.get("attachment_ids") or []
        if not isinstance(attachment_ids, list):
            return JsonResponse(
                {"message": "attachment_ids must be a list", "status": 400},
                status=400,
            )
        if not message_text and not attachment_ids:
            return JsonResponse(
                {
                    "message": "message or attachment_ids is required",
                    "status": 400,
                },
                status=400,
            )

        try:
            msg = deliver_human_message(
                conversation,
                takeover,
                message_text,
                attachment_ids=[str(aid) for aid in attachment_ids],
            )
        except ValueError:
            return JsonResponse(
                {
                    "message": "message or attachment_ids is required",
                    "status": 400,
                },
                status=400,
            )

        return JsonResponse(
            {"message": "Message sent", "message_id": msg.id, "status": 201},
            status=201,
        )

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class GalleryView(View):
    """List agent-generated attachments across the user's conversations."""

    def get(self, request):
        user = request.user
        if not user or not getattr(user, "id", None):
            return JsonResponse({"message": "Unauthorized", "status": 401}, status=401)

        gallery_type = (request.GET.get("type") or "image").strip().lower()
        from api.messaging.gallery import GALLERY_TYPES, list_gallery_items

        if gallery_type not in GALLERY_TYPES:
            return JsonResponse(
                {
                    "message": f"type must be one of: {', '.join(GALLERY_TYPES)}",
                    "status": 400,
                },
                status=400,
            )

        try:
            limit = int(request.GET.get("limit") or 48)
        except (TypeError, ValueError):
            limit = 48
        try:
            offset = int(request.GET.get("offset") or 0)
        except (TypeError, ValueError):
            offset = 0

        tag_id = None
        tag_raw = (request.GET.get("tag_id") or "").strip()
        if tag_raw:
            try:
                tag_id = int(tag_raw)
            except ValueError:
                return JsonResponse(
                    {"message": "tag_id must be an integer", "status": 400},
                    status=400,
                )

        gallery_items = list_gallery_items(
            user=user,
            gallery_type=gallery_type,
            limit=limit,
            offset=offset,
            tag_id=tag_id,
            query=(request.GET.get("q") or "").strip(),
        )
        return JsonResponse(gallery_items, safe=False)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class GalleryItemView(View):
    """Get, patch visibility, or delete a gallery attachment."""

    def get(self, request, attachment_id):
        user = request.user
        if not user or not getattr(user, "id", None):
            return JsonResponse({"message": "Unauthorized", "status": 401}, status=401)

        from api.messaging.gallery import get_gallery_attachment

        attachment_lookup = get_gallery_attachment(user=user, attachment_id=attachment_id)
        if not attachment_lookup.get("ok"):
            return JsonResponse(
                {"message": "Attachment not found", "status": 404},
                status=404,
            )
        return JsonResponse({"status": "ok", "item": attachment_lookup["item"]})

    def delete(self, request, attachment_id):
        user = request.user
        if not user or not getattr(user, "id", None):
            return JsonResponse({"message": "Unauthorized", "status": 401}, status=401)

        from api.messaging.gallery import delete_gallery_attachment

        deletion_result = delete_gallery_attachment(user=user, attachment_id=attachment_id)
        if not deletion_result.get("ok"):
            return JsonResponse(
                {"message": "Attachment not found", "status": 404},
                status=404,
            )
        return JsonResponse({"status": "deleted", "id": deletion_result["id"]})

    def patch(self, request, attachment_id):
        user = request.user
        if not user or not getattr(user, "id", None):
            return JsonResponse({"message": "Unauthorized", "status": 401}, status=401)

        try:
            payload = json.loads(request.body) if request.body else {}
        except json.JSONDecodeError:
            return JsonResponse({"message": "Invalid JSON", "status": 400}, status=400)

        visibility = payload.get("visibility")
        has_tag_ids = "tag_ids" in payload
        has_name = isinstance(payload.get("name"), str)
        if (not visibility or not isinstance(visibility, str)) and not has_tag_ids and not has_name:
            return JsonResponse(
                {"message": "visibility, tag_ids, or name is required", "status": 400},
                status=400,
            )

        from api.messaging.gallery import (
            update_gallery_attachment_name,
            update_gallery_attachment_tags,
            update_gallery_attachment_visibility,
        )
        from api.messaging.organization_tags import parse_tag_ids_payload

        item = None
        if has_name:
            name_update = update_gallery_attachment_name(
                user=user,
                attachment_id=attachment_id,
                name=payload.get("name") or "",
            )
            if name_update.get("error") == "not_found":
                return JsonResponse(
                    {"message": "Attachment not found", "status": 404},
                    status=404,
                )
            if name_update.get("error") == "forbidden":
                return JsonResponse(
                    {"message": "Not allowed to change this attachment", "status": 403},
                    status=403,
                )
            if not name_update.get("ok"):
                return JsonResponse(
                    {
                        "message": name_update.get("message") or "Invalid name",
                        "status": 400,
                    },
                    status=400,
                )
            item = name_update["item"]

        if visibility and isinstance(visibility, str):
            visibility_update = update_gallery_attachment_visibility(
                user=user,
                attachment_id=attachment_id,
                visibility=visibility,
                role_ids=payload.get("role_ids"),
            )
            if visibility_update.get("error") == "not_found":
                return JsonResponse(
                    {"message": "Attachment not found", "status": 404},
                    status=404,
                )
            if visibility_update.get("error") == "forbidden":
                return JsonResponse(
                    {"message": "Not allowed to change this attachment", "status": 403},
                    status=403,
                )
            if not visibility_update.get("ok"):
                return JsonResponse(
                    {
                        "message": visibility_update.get("message") or "Invalid visibility",
                        "status": 400,
                    },
                    status=400,
                )
            item = visibility_update["item"]

        if has_tag_ids:
            try:
                tag_ids = parse_tag_ids_payload(payload.get("tag_ids"))
            except ValueError as exc:
                return JsonResponse({"message": str(exc), "status": 400}, status=400)
            tags_update = update_gallery_attachment_tags(
                user=user,
                attachment_id=attachment_id,
                tag_ids=tag_ids if tag_ids is not None else [],
            )
            if tags_update.get("error") == "not_found":
                return JsonResponse(
                    {"message": "Attachment not found", "status": 404},
                    status=404,
                )
            if tags_update.get("error") == "forbidden":
                return JsonResponse(
                    {"message": "Not allowed to change this attachment", "status": 403},
                    status=403,
                )
            if not tags_update.get("ok"):
                return JsonResponse(
                    {
                        "message": tags_update.get("message") or "Invalid tag_ids",
                        "status": 400,
                    },
                    status=400,
                )
            item = tags_update["item"]

        return JsonResponse({"status": "updated", "item": item})

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class UserScheduledTasksView(View):
    """List scheduled tasks created by the authenticated user (all conversations)."""

    def get(self, request):
        user = request.user
        if not user or not getattr(user, "id", None):
            return JsonResponse({"message": "Unauthorized", "status": 401}, status=401)

        include_finished_raw = (request.GET.get("include_finished") or "").strip().lower()
        include_finished = include_finished_raw in ("1", "true", "yes")
        try:
            limit = int(request.GET.get("limit") or 50)
        except (TypeError, ValueError):
            limit = 50

        from api.messaging.schedule_service import list_scheduled_tasks_for_user

        scheduled_tasks = list_scheduled_tasks_for_user(
            user_id=user.id,
            include_finished=include_finished,
            limit=limit,
        )
        return JsonResponse(scheduled_tasks, safe=False)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ConversationScheduledTasksView(View):
    """List scheduled tasks for a conversation."""

    def get(self, request, conversation_id):
        user = request.user
        try:
            conversation = Conversation.objects.get(id=conversation_id)
        except Conversation.DoesNotExist:
            return JsonResponse(
                {"message": "Conversation not found", "status": 404},
                status=404,
            )

        if not _user_can_access_conversation(user, conversation):
            return JsonResponse(
                {"message": "Conversation not found", "status": 404},
                status=404,
            )

        include_finished_raw = (request.GET.get("include_finished") or "").strip().lower()
        include_finished = include_finished_raw in ("1", "true", "yes")
        try:
            limit = int(request.GET.get("limit") or 50)
        except (TypeError, ValueError):
            limit = 50

        from api.messaging.schedule_service import list_scheduled_tasks_for_conversation

        scheduled_tasks = list_scheduled_tasks_for_conversation(
            conversation_id=str(conversation.id),
            organization_id=conversation.organization_id,
            include_finished=include_finished,
            limit=limit,
        )
        return JsonResponse(scheduled_tasks, safe=False)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class ScheduledConversationTaskDetailView(View):
    """Update or cancel a scheduled conversation task."""

    def _get_accessible_task(self, user, task_id):
        try:
            task = ScheduledConversationTask.objects.select_related(
                "conversation"
            ).get(id=task_id)
        except (ScheduledConversationTask.DoesNotExist, ValueError, TypeError):
            return None
        if not _user_can_access_conversation(user, task.conversation):
            return None
        return task

    def patch(self, request, task_id):
        user = request.user
        task = self._get_accessible_task(user, task_id)
        if task is None:
            return JsonResponse(
                {"message": "Scheduled task not found", "status": 404},
                status=404,
            )

        try:
            body = json.loads(request.body or b"{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            return JsonResponse(
                {"message": "Invalid JSON body", "status": 400},
                status=400,
            )

        if "capabilities" not in body:
            return JsonResponse(
                {"message": "capabilities is required", "status": 400},
                status=400,
            )

        from api.messaging.schedule_service import (
            ScheduleServiceError,
            update_scheduled_task_capabilities,
        )

        try:
            capabilities_update = update_scheduled_task_capabilities(
                task_id=str(task.id),
                capabilities=body.get("capabilities"),
                conversation_id=str(task.conversation_id),
            )
        except ScheduleServiceError as exc:
            return JsonResponse(
                {"message": exc.message, "status": exc.status_code},
                status=exc.status_code,
            )
        return JsonResponse(capabilities_update, safe=False)

    def delete(self, request, task_id):
        user = request.user
        task = self._get_accessible_task(user, task_id)
        if task is None:
            return JsonResponse(
                {"message": "Scheduled task not found", "status": 404},
                status=404,
            )

        from api.messaging.schedule_service import (
            ScheduleServiceError,
            cancel_scheduled_task,
        )

        try:
            cancel_result = cancel_scheduled_task(
                task_id=str(task.id),
                conversation_id=str(task.conversation_id),
            )
        except ScheduleServiceError as exc:
            return JsonResponse(
                {"message": exc.message, "status": exc.status_code},
                status=exc.status_code,
            )

        if not cancel_result.get("success"):
            return JsonResponse(
                {
                    "message": cancel_result.get("message") or "Cannot cancel task",
                    "status": 400,
                    **cancel_result,
                },
                status=400,
            )
        return JsonResponse(cancel_result, safe=False)

