from django.db import models
import uuid
from django.utils.text import slugify
from api.providers.models import AIProvider
from api.utils.openai_functions import create_structured_completion
from pydantic import BaseModel, Field
from datetime import datetime
from api.utils.color_printer import printer

class ExampleStructure(BaseModel):
    example: str = Field(description="An example of a good response")

DEFAULT_CHARACTER = """
You are an useful assistant.
"""

DEFAULT_SYSTEM_PROMPT = """
{{act_as}}

The following context may be useful for your task:
```
{{context}}
```
"""

DEFAULT_PRICING = {
    "text": {
        "prompt": "2.50 USD / 1000000",
        "output": "10 USD / 1000000",
    },
}

def default_pricing():
    return DEFAULT_PRICING

def default_reasoning_levels():
    return []

DEFAULT_LANGUAGE_MODEL_LIST_SLUG = "default"


class LanguageModel(models.Model):
    provider = models.ForeignKey(AIProvider, on_delete=models.CASCADE)

    slug = models.CharField(max_length=100, unique=True, blank=True)
    name = models.CharField(max_length=100)
    pricing = models.JSONField(default=default_pricing)
    is_reasoning_model = models.BooleanField(default=False)
    reasoning_levels = models.JSONField(default=default_reasoning_levels, blank=True)
    context_window = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Published context window, in tokens.",
    )
    lists = models.ManyToManyField(
        "LanguageModelList",
        through="LanguageModelListMembership",
        related_name="language_models",
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.provider.name})"


class LanguageModelList(models.Model):
    slug = models.CharField(max_length=100, unique=True)
    name = models.CharField(max_length=100)

    def __str__(self):
        return self.slug


class LanguageModelListMembership(models.Model):
    list = models.ForeignKey(
        LanguageModelList,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    language_model = models.ForeignKey(
        LanguageModel,
        on_delete=models.CASCADE,
        related_name="list_memberships",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["list", "language_model"],
                name="uniq_languagemodellistmembership_list_model",
            ),
        ]

    def __str__(self):
        return f"{self.language_model_id} in {self.list_id}"


def language_models_for_organization(organization):
    if organization is not None and organization.language_model_list_id:
        return LanguageModel.objects.filter(
            list_memberships__list_id=organization.language_model_list_id
        ).distinct()
    return LanguageModel.objects.all()

class AgentKind(models.TextChoices):
    CONVERSATIONAL_AGENT = "conversational_agent", "Conversational agent"
    PLATFORM_ASSISTANT = "platform_assistant", "Platform assistant"
    COMPLIANCE_ASSISTANT = "compliance_assistant", "Compliance assistant"

class AgentIcon(models.TextChoices):
    ROBOT = "robot", "Robot"
    SPARKLES = "sparkles", "Sparkles"
    USER = "user", "Person"
    USERS = "users", "People"
    MESSAGE = "message", "Message"
    HEADSET = "headset", "Headset"
    BRIEFCASE = "briefcase", "Briefcase"
    BUILDING = "building", "Building"
    BUILDING_BANK = "building-bank", "Bank"
    SCALE = "scale", "Scale"
    GAVEL = "gavel", "Gavel"
    SHIELD = "shield", "Shield"
    SHIELD_CHECK = "shield-check", "Verified shield"
    LOCK = "lock", "Lock"
    BOOK = "book", "Book"
    BOOKS = "books", "Books"
    SCHOOL = "school", "School"
    FILE_TEXT = "file-text", "Document"
    SEARCH = "search", "Search"
    BULB = "bulb", "Idea"
    CHART_BAR = "chart-bar", "Chart"
    CALCULATOR = "calculator", "Calculator"
    DATABASE = "database", "Database"
    CODE = "code", "Code"
    STETHOSCOPE = "stethoscope", "Health"
    LEAF = "leaf", "Leaf"
    WORLD = "world", "World"
    MAIL = "mail", "Mail"
    PHONE = "phone", "Phone"
    STAR = "star", "Star"

class Agent(models.Model):

    VOICE_OPTIONS = ["allow", ""]
    MODEL_PROVIDER_CHOICES = [
        ("openai", "OpenAI"),
        ("google", "Google"),
        ("ollama", "Ollama"),
        ("anthropic", "Anthropic"),
    ]

    name = models.CharField(max_length=255)
    icon = models.CharField(
        max_length=40,
        choices=AgentIcon.choices,
        default=AgentIcon.ROBOT,
    )
    slug = models.SlugField(unique=True, blank=True, max_length=100)
    model_slug = models.CharField(
        max_length=100, default="gpt-4o-mini", null=True, blank=True
    )
    llm = models.ForeignKey(
        LanguageModel, on_delete=models.SET_NULL, null=True, blank=True
    )
    reasoning_level = models.CharField(max_length=20, blank=True, default="")

    model_provider = models.CharField(
        max_length=20, choices=MODEL_PROVIDER_CHOICES, default="openai"
    )
    system_prompt = models.TextField(default=DEFAULT_SYSTEM_PROMPT)

    salute = models.TextField()
    act_as = models.TextField(
        default=DEFAULT_CHARACTER, help_text="How should the AI act?"
    )
    description = models.TextField(
        blank=True,
        default="",
        help_text=(
            "Short specialty description for humans and other agents "
            "(e.g. list_agents / handoff). Not injected into the system prompt."
        ),
    )

    default_voice = models.ForeignKey(
        "voices.Voice",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="agents",
    )
    user = models.ForeignKey(
        "auth.User", on_delete=models.CASCADE, null=True, blank=True
    )
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="agents",
        help_text="Organization this agent belongs to. If set, all members of the organization can use it."
    )

    allowed_roles = models.ManyToManyField(
        "authenticate.Role",
        through="RoleAgentAssignment",
        blank=True,
        related_name="agents_with_access",
        help_text=(
            "If empty, all organization members can access this agent. "
            "If set, only users with any of these roles (or the org owner) can access it."
        ),
    )

    agent_kind = models.CharField(
        max_length=32,
        choices=AgentKind.choices,
        default=AgentKind.CONVERSATIONAL_AGENT,
    )

    is_public = models.BooleanField(default=False)
    default = models.BooleanField(default=False)
    max_tokens = models.IntegerField(null=True, blank=True, default=4000)
    profile_picture_url = models.URLField(null=True, blank=True, max_length=500)

    profile_picture_src = models.TextField(null=True, blank=True)

    conversation_title_prompt = models.TextField(
        blank=True,
        null=True,
        help_text="Prompt personalizado para generar títulos de conversaciones. Si está vacío, se usa el prompt por defecto."
    )

    pre_approved_tools = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "Tool names this agent may use in main chat and scheduled runs. "
            "Source of truth for web chat (and schedules); channel surfaces "
            "(WhatsApp / widget / MCP) keep their own capability lists."
        ),
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization"],
                condition=models.Q(agent_kind=AgentKind.PLATFORM_ASSISTANT),
                name="unique_platform_assistant_per_org",
            ),
            models.UniqueConstraint(
                fields=["organization"],
                condition=models.Q(agent_kind=AgentKind.COMPLIANCE_ASSISTANT),
                name="unique_compliance_assistant_per_org",
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.agent_kind == AgentKind.PLATFORM_ASSISTANT and not self.organization_id:
            raise ValidationError(
                {"organization": "Platform assistants must belong to an organization."}
            )
        if self.agent_kind == AgentKind.COMPLIANCE_ASSISTANT and not self.organization_id:
            raise ValidationError(
                {"organization": "Compliance assistants must belong to an organization."}
            )

    def save(self, *args, **kwargs):

        if not self.slug:
            self.slug = slugify(self.name + "-" + str(uuid.uuid4()))[:100]

        if not self.llm:
            preferred_slug = self.model_slug or "gpt-5.2"
            qs = language_models_for_organization(self.organization)
            llm = qs.filter(slug=preferred_slug).first()
            if not llm and self.model_provider:
                llm = qs.filter(provider__name__iexact=self.model_provider).first()
            if not llm:
                llm = qs.first()
            if not llm:
                raise ValueError(
                    "No LanguageModel records exist. Seed models before creating agents."
                )
            self.llm = llm
            self.model_slug = llm.slug

        super().save(*args, **kwargs)

    def format_prompt(self, context: str = ""):
        formatted = self.system_prompt.replace("{{act_as}}", self.act_as).replace(
            "{{context}}", context
        )
        return formatted

    def answer(
        self,
        context: str = "",
        user_message: str = "Hello, who are you?",
        response_format: BaseModel = ExampleStructure,
    ):
        context, sources = self.append_rag_context(context)
        _system = self.format_prompt(context=context)

        current_datetime = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        _system += f"\nThe current date and time is {current_datetime} in you need to use it in your response"
        from api.privacy.scope import using_privacy_organization

        with using_privacy_organization(self.organization_id):
            response = create_structured_completion(
                system_prompt=_system,
                user_prompt=user_message,
                model="gpt-4o-mini",
                response_format=response_format,
            )

        return response

    def serialize(self):
        from .serializers import AgentSerializer

        serializer = AgentSerializer(self)
        return serializer.data

    def get_collection(self):
        from api.rag.models import Collection

        printer.blue(f"Getting collection for agent {self.id}")
        try:
            return Collection.objects.get(agent=self, user=None)
        except Collection.DoesNotExist:
            return None

    def append_rag_context(self, context: str = ""):
        from api.rag.managers import chroma_client
        from api.rag.actions import querify_context, extract_rag_results

        collection = self.get_collection()
        if not collection:
            return context, []

        queries = querify_context(context)
        results = chroma_client.get_results(
            collection_name=collection.slug,
            query_texts=queries.queries,
            n_results=4,
        )

        return extract_rag_results({"results": results}, context)

    def generate_profile_picture(self):
        from .tasks import async_generate_agent_profile_picture

        async_generate_agent_profile_picture.delay(self.id)

class AgentPhrase(models.Model):
    class Moment(models.TextChoices):
        START = "start", "Start"
        FINISH = "finish", "Finish"
        FAIL = "fail", "Fail"

    class Language(models.TextChoices):
        SPANISH = "es", "Spanish"
        ENGLISH = "en", "English"

    agent = models.ForeignKey(Agent, on_delete=models.CASCADE, related_name="phrases")
    moment = models.CharField(max_length=16, choices=Moment.choices)
    language = models.CharField(max_length=8, choices=Language.choices)
    text = models.CharField(max_length=160)
    is_custom = models.BooleanField(default=False)
    prompt_fingerprint = models.CharField(max_length=64, blank=True, default="")
    voice = models.ForeignKey(
        "voices.Voice",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    audio = models.FileField(upload_to="agent_phrases/", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.text


class AgentSession(models.Model):
    """
    Records one agent loop execution for audit, debugging, and reproducibility.

    Inputs and outputs are validated via Pydantic schemas before storage.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(
        "messaging.Conversation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="agent_sessions",
    )
    user_message = models.ForeignKey(
        "messaging.Message",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="agent_sessions_as_user_message",
    )
    assistant_message = models.ForeignKey(
        "messaging.Message",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="agent_sessions_as_assistant_message",
    )

    task_type = models.CharField(max_length=50, default="chat_message")
    inputs = models.JSONField(default=dict)
    outputs = models.JSONField(default=dict)
    event_log = models.JSONField(default=list, blank=True)
    anonymization_log = models.JSONField(null=True, blank=True)

    iterations = models.PositiveIntegerField(default=0)
    tool_calls_count = models.PositiveIntegerField(default=0)
    total_duration = models.FloatField(null=True, blank=True)
    agent_index = models.PositiveSmallIntegerField(default=0)

    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    dismissed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"AgentSession({self.id}) {self.task_type}"

class RoleAgentAssignment(models.Model):
    """
    Through model: which roles can access a given organization agent.

    If an organization agent has zero assignments, it is accessible to all org members.
    If it has one or more assignments, it is only accessible to users with an active
    RoleAssignment for any of those roles (or the organization owner).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    role = models.ForeignKey(
        "authenticate.Role",
        on_delete=models.CASCADE,
        related_name="agent_access_assignments",
    )
    agent = models.ForeignKey(
        "ai_layers.Agent",
        on_delete=models.CASCADE,
        related_name="role_access_assignments",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["role", "agent"],
                name="unique_role_agent_access",
            )
        ]

    def __str__(self):
        return f"RoleAgentAssignment(role={self.role_id}, agent={self.agent_id})"

class MCPClient(models.Model):
    """
    API credential for external MCP clients (Cursor, Claude, other services).

    Each credential is scoped to a user and optionally limited to specific agents.
    When allowed_agents is empty, all agents accessible to the user are exposed.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    key = models.CharField(max_length=64, unique=True, db_index=True, blank=True)
    name = models.CharField(max_length=255)
    user = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="mcp_clients",
    )
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mcp_clients",
    )
    allowed_agents = models.ManyToManyField(
        "ai_layers.Agent",
        blank=True,
        related_name="mcp_clients",
        help_text="If empty, all accessible agents are exposed via MCP.",
    )
    allowed_tool_names = models.JSONField(
        default=list,
        blank=True,
        help_text="Agent tools enabled for runs via this credential. Empty = basic MCP preset.",
    )
    scopes = models.JSONField(default=list, blank=True)
    revoked = models.BooleanField(default=False)
    last_used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"MCPClient({self.name}, user={self.user_id})"

    def save(self, *args, **kwargs):
        if not self.key:
            self.key = uuid.uuid4().hex + uuid.uuid4().hex[:16]
        super().save(*args, **kwargs)

    @classmethod
    def get_valid(cls, key: str):
        if not key:
            return None
        return cls.objects.filter(key=key, revoked=False).select_related("user").first()
