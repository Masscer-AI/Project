from django.urls import path
from .composer_context import ComposerContextView
from .views import (
    AgentView,
    AgentTaskView,
    PlatformAgentTaskView,
    ComplianceAgentTaskView,
    ComplianceConversationView,
    LanguageModelView,
    get_formatted_system_prompt,
    create_random_agent,
    agent_sessions_for_message,
    agent_session_execution_log_for_message,
    cancel_agent_task,
    agent_task_status,
    agent_tool_groups,
    regenerate_agent_description_view,
)
from .live_views import (
    live_conversation,
    live_session,
    live_usage,
    live_voice_options,
)
from .phrase_views import AgentPhraseView, AgentPhrasesView
from .mcp_views import (
    mcp_list_agents,
    mcp_run_agent,
    mcp_task_result,
    mcp_download_attachment,
    mcp_credentials,
    mcp_credential_detail,
    mcp_connection_config,
    mcp_tool_presets,
)

app_name = "ai_layers"

urlpatterns = [
    path("agents/", AgentView.as_view(), name="agents_list"),
    path("agents/create/random/", create_random_agent, name="create_random_agent"),
    path("agents/tool-groups/", agent_tool_groups, name="agent_tool_groups"),
    path("agents/<slug:slug>/", AgentView.as_view(), name="agents_single"),
    path(
        "agents/<slug:slug>/regenerate-description/",
        regenerate_agent_description_view,
        name="agents_regenerate_description",
    ),
    path(
        "agents/<slug:slug>/phrases/",
        AgentPhrasesView.as_view(),
        name="agent_phrases",
    ),
    path(
        "agents/<slug:slug>/phrases/<int:phrase_id>/",
        AgentPhraseView.as_view(),
        name="agent_phrase",
    ),
    path("models/", LanguageModelView.as_view(), name="models_list"),
    path("models/<str:slug>/", LanguageModelView.as_view(), name="models_single"),
    path(
        "system_prompt/",
        get_formatted_system_prompt,
        name="get_formatted_system_prompt",
    ),
    path("agent-task/conversation/", AgentTaskView.as_view(), name="agent_task_conversation"),
    path(
        "composer-context/",
        ComposerContextView.as_view(),
        name="composer_context",
    ),
    path("live/session/", live_session, name="live_session"),
    path("live/usage/", live_usage, name="live_usage"),
    path("live/conversation/", live_conversation, name="live_conversation"),
    path("live/options/", live_voice_options, name="live_voice_options"),
    path("agent-task/platform/", PlatformAgentTaskView.as_view(), name="agent_task_platform"),
    path("agent-task/compliance/", ComplianceAgentTaskView.as_view(), name="agent_task_compliance"),
    path(
        "compliance/conversation/",
        ComplianceConversationView.as_view(),
        name="compliance_conversation",
    ),
    path("agent-task/cancel/", cancel_agent_task, name="cancel_agent_task"),
    path("agent-task/status/", agent_task_status, name="agent_task_status"),
    path("agent-sessions/", agent_sessions_for_message, name="agent_sessions_for_message"),
    path(
        "agent-sessions/execution-log/",
        agent_session_execution_log_for_message,
        name="agent_session_execution_log_for_message",
    ),
    path("mcp/agents/", mcp_list_agents, name="mcp_list_agents"),
    path("mcp/run/", mcp_run_agent, name="mcp_run_agent"),
    path("mcp/result/<str:task_id>/", mcp_task_result, name="mcp_task_result"),
    path(
        "mcp/attachments/<uuid:attachment_id>/",
        mcp_download_attachment,
        name="mcp_download_attachment",
    ),
    path("mcp/credentials/", mcp_credentials, name="mcp_credentials"),
    path(
        "mcp/credentials/<uuid:credential_id>/",
        mcp_credential_detail,
        name="mcp_credential_detail",
    ),
    path("mcp/connection-config/", mcp_connection_config, name="mcp_connection_config"),
    path("mcp/tool-presets/", mcp_tool_presets, name="mcp_tool_presets"),
]
