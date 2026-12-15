import logging
import os
import uuid

from django.contrib.auth.models import User
from django.db import models
from django.db.models import Q
from django.utils import timezone

from api.authenticate.models import PublishableToken, Organization

logger = logging.getLogger(__name__)

def _message_attachment_expires_default():
    return timezone.now() + timezone.timedelta(days=30)


def _status_after_new_message(conversation) -> str | None:
    if conversation.status not in ("active", "inactive"):
        return None
    if not conversation.ws_number_id or not conversation.whatsapp_user_number:
        return "active"
    others = Conversation.objects.filter(
        ws_number_id=conversation.ws_number_id,
        whatsapp_user_number=conversation.whatsapp_user_number,
        status="active",
    ).exclude(pk=conversation.pk)
    if not others.exists():
        return "active"
    if conversation.status == "inactive":
        return None
    newer_exists = others.filter(created_at__gt=conversation.created_at).exists()
    if not newer_exists:
        newer_exists = others.filter(
            created_at=conversation.created_at,
            pk__gt=conversation.pk,
        ).exists()
    if newer_exists:
        return "inactive"
    others.update(status="inactive")
    return "active"


def attachment_display_name(att, fallback: str = "file") -> str:
    metadata = getattr(att, "metadata", None)
    if isinstance(metadata, dict):
        raw = metadata.get("name")
        if isinstance(raw, str) and raw.strip():
            return raw.strip().replace("\\", "/").split("/")[-1][:255]
    file_field = getattr(att, "file", None)
    stored = getattr(file_field, "name", None) if file_field else None
    if stored:
        return str(stored).split("/")[-1]
    return fallback

class Conversation(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("inactive", "Inactive"),
        ("archived", "Archived"),
        ("deleted", "Deleted"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="conversations",
        help_text="Organization that owns this conversation"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    title = models.CharField(max_length=255, blank=True, null=True)
    public_token = models.ForeignKey(
        PublishableToken, on_delete=models.SET_NULL, null=True, blank=True
    )
    chat_widget = models.ForeignKey(
        "ChatWidget",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conversations",
    )
    widget_visitor_session = models.ForeignKey(
        "WidgetVisitorSession",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conversations",
    )
    ws_number = models.ForeignKey(
        "whatsapp.WSNumber",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conversations",
    )
    ws_contact = models.ForeignKey(
        "whatsapp.WSContact",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conversations",
    )
    whatsapp_user_number = models.CharField(
        max_length=30,
        null=True,
        blank=True,
        db_index=True,
    )
    whatsapp_last_inbound_wamid = models.CharField(
        max_length=255,
        null=True,
        blank=True,
    )
    tags = models.JSONField(
        default=list, 
        blank=True,
        help_text="Lista de IDs de tags asociadas a esta conversación (solo tags habilitadas)"
    )
    background_image_src = models.TextField(blank=True, null=True)
    summary = models.TextField(blank=True, null=True, help_text="Resumen de la conversación generado por la IA")
    compaction_note = models.TextField(
        blank=True,
        default="",
        help_text="Folded record of messages older than the live tail. Empty until the first compaction.",
    )
    compacted_through_message_id = models.PositiveBigIntegerField(
        null=True,
        blank=True,
        help_text="Last message id included in compaction_note.",
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    last_message_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    pending_analysis = models.BooleanField(
        default=False,
        help_text="Indica si la conversación tiene un análisis pendiente de procesar"
    )
    metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text="Structured metadata (validated via ConversationMetadata schema), e.g. related_agents",
    )

    def __str__(self):
        if self.title:
            return self.title

        return f"Conversation({self.id})"

    def cut_from(self, message_id):
        Message.objects.filter(conversation=self, id__gt=message_id).delete()

    def generate_title(self):
        if self.title:
            logger.info(
                "conversation.generate_title skipped (already has title): id=%s title_preview=%r",
                self.id,
                (self.title[:80] + "…") if len(self.title) > 80 else self.title,
            )
            return
        from .tasks import async_generate_conversation_title

        cid = str(self.id)
        logger.info(
            "conversation.generate_title enqueue async_generate_conversation_title: id=%s",
            cid,
        )
        try:
            async_generate_conversation_title.delay(cid)
        except Exception:
            logger.exception(
                "conversation.generate_title failed to enqueue Celery task: id=%s",
                cid,
            )
            raise

    def get_all_messages_context(self):
        return "\n".join(
            [f"{message.type}: {message.text}\n" for message in self.messages.all()]
        )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ws_number", "whatsapp_user_number"],
                condition=Q(ws_number__isnull=False)
                & Q(whatsapp_user_number__isnull=False)
                & Q(status="active"),
                name="uniq_whatsapp_thread_active",
            ),
        ]

class ConversationTakeover(models.Model):
    """Human operator temporarily replaces the AI agent on a conversation."""

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        INACTIVE = "INACTIVE", "Inactive"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="takeovers",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="conversation_takeovers",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text="Validated via ConversationTakeoverMetadata (e.g. ended_reason)",
    )
    announcement_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["conversation"],
                condition=Q(status="ACTIVE"),
                name="uniq_active_takeover_per_conversation",
            ),
        ]

    def __str__(self):
        return f"ConversationTakeover({self.id}, {self.status})"

class MessageAttachment(models.Model):
    """
    Files attached to messages (images, audio, generated docs, etc.).

    Visibility (personal / organization / roles / link) is independent of the
    conversation the file was created in. Conversation/message are provenance.
    """

    class Visibility(models.TextChoices):
        PERSONAL = "personal", "Personal"
        ORGANIZATION = "organization", "Organization"
        ROLES = "roles", "Roles"
        LINK = "link", "Anyone with the link"

    KIND_CHOICES = [
        ("file", "File"),
        ("rag_document", "RAG Document"),
        ("website", "Website"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    message = models.ForeignKey(
        "Message",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="attachment_files",
        help_text="The message this attachment belongs to (set when message is created)",
    )
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="message_attachments",
        help_text="Conversation context; required when uploading before message exists",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="message_attachments",
        help_text="Owner (uploader or the user who ran the generating agent).",
    )
    agent = models.ForeignKey(
        "ai_layers.Agent",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="message_attachments",
        help_text="Agent that generated this file, if any. Attribution only.",
    )
    kind = models.CharField(
        max_length=20,
        choices=KIND_CHOICES,
        default="file",
        help_text="Attachment kind: file upload, RAG document reference, or website reference",
    )
    file = models.FileField(upload_to="message_attachments/%Y/%m/", null=True, blank=True)
    rag_document = models.ForeignKey(
        "rag.Document",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="message_attachments",
    )
    url = models.URLField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    content_type = models.CharField(max_length=100, blank=True, default="")
    visibility = models.CharField(
        max_length=20,
        choices=Visibility.choices,
        default=Visibility.PERSONAL,
        db_default="personal",
        db_index=True,
        help_text=(
            "Who can list/read this attachment: me, organization, selected roles, "
            "or anyone with the id/link."
        ),
    )
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="message_attachments",
        help_text="Organization scope when visibility is organization, roles, or link.",
    )
    allowed_roles = models.ManyToManyField(
        "authenticate.Role",
        blank=True,
        related_name="allowed_message_attachments",
        help_text=(
            "When visibility is roles, users with any of these roles "
            "(or the org owner) can access."
        ),
    )
    expires_at = models.DateTimeField(
        default=_message_attachment_expires_default,
        help_text="After this date the attachment can be deleted (default: 30 days)",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    tag_ids = models.JSONField(
        default=list,
        blank=True,
        help_text="Organization tag ids (same catalog as conversation tags).",
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"MessageAttachment({self.id}, kind={self.kind})"

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.kind == "file":
            if not self.file:
                raise ValidationError({"file": "file is required when kind='file'."})
            if self.rag_document_id:
                raise ValidationError(
                    {"rag_document": "rag_document must be empty when kind='file'."}
                )
            if self.url:
                raise ValidationError({"url": "url must be empty when kind='file'."})
            if self.expires_at is None:
                metadata = self.metadata if isinstance(self.metadata, dict) else {}
                if not metadata.get("compliance"):
                    self.expires_at = _message_attachment_expires_default()
        elif self.kind == "rag_document":
            if not self.rag_document_id:
                raise ValidationError(
                    {"rag_document": "rag_document is required when kind='rag_document'."}
                )
            if self.file:
                raise ValidationError({"file": "file must be empty when kind='rag_document'."})
            if self.url:
                raise ValidationError({"url": "url must be empty when kind='rag_document'."})
            self.expires_at = None
            self.content_type = self.content_type or "application/rag_document"
        elif self.kind == "website":
            if not self.url:
                raise ValidationError({"url": "url is required when kind='website'."})
            if self.file:
                raise ValidationError({"file": "file must be empty when kind='website'."})
            if self.rag_document_id:
                raise ValidationError(
                    {"rag_document": "rag_document must be empty when kind='website'."}
                )
            self.expires_at = None
            self.content_type = self.content_type or "text/html"
        else:
            raise ValidationError({"kind": f"Unknown kind '{self.kind}'."})

        vis = self.visibility or self.Visibility.PERSONAL
        if vis == self.Visibility.PERSONAL:
            if self.organization_id:
                raise ValidationError(
                    {"organization": "Must be empty when visibility is personal."}
                )
        elif vis in (self.Visibility.ORGANIZATION, self.Visibility.ROLES):
            if not self.organization_id:
                raise ValidationError(
                    {"organization": f"Required when visibility is {vis}."}
                )

    def save(self, *args, **kwargs):
        if not (self.visibility or "").strip():
            self.visibility = self.Visibility.PERSONAL
        super().save(*args, **kwargs)

class Message(models.Model):
    TYPE_CHOICES = [
        ("user", "User"),
        ("assistant", "Assistant"),
    ]

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="messages"
    )
    type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    text = models.TextField()
    metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text="Channel-specific metadata (e.g. WhatsApp WAMID, reaction emoji)",
    )
    attachments = models.JSONField(default=list, blank=True)
    versions = models.JSONField(default=list, blank=True)
    rag_sources = models.JSONField(default=list, blank=True)
    browse_sources = models.JSONField(default=list, blank=True)
    agents = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.type}: {self.text[:50]}"

    def save(self, *args, **kwargs):
        is_create = self.pk is None
        super().save(*args, **kwargs)
        if is_create and self.conversation_id:
            conv = self.conversation
            conv.last_message_at = self.created_at
            update_fields = ["last_message_at", "updated_at"]
            next_status = _status_after_new_message(conv)
            if next_status is not None:
                conv.status = next_status
                update_fields.append("status")
            conv.save(update_fields=update_fields)

class SharedConversation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    valid_until = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"SharedConversation({self.id})"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)

class FileShare(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    attachments = models.ManyToManyField(
        MessageAttachment,
        related_name="file_shares",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="file_shares",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="file_shares",
    )
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="file_shares",
    )
    expires_at = models.DateTimeField()
    max_downloads = models.PositiveIntegerField(null=True, blank=True)
    download_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"FileShare({self.id})"

def chat_widget_avatar_upload_path(instance, filename):
    ext = filename.split(".")[-1].lower()
    return os.path.join("chat_widgets", "avatars", f"{instance.id}.{ext}")

class ChatWidget(models.Model):
    token = models.CharField(max_length=64, unique=True, db_index=True, blank=True)
    name = models.CharField(max_length=255)
    enabled = models.BooleanField(default=True)
    avatar_image = models.TextField(blank=True, default="")
    avatar = models.ImageField(
        upload_to=chat_widget_avatar_upload_path,
        null=True,
        blank=True,
    )
    style = models.JSONField(default=dict, blank=True)
    first_message = models.TextField(blank=True, default="")
    capabilities = models.JSONField(default=list, blank=True)
    agent = models.ForeignKey(
        "ai_layers.Agent", on_delete=models.SET_NULL, null=True, blank=True
    )
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.token:
            self.token = uuid.uuid4().hex
        super().save(*args, **kwargs)

    def __str__(self):
        return f"ChatWidget({self.name})"

class WidgetVisitorSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    widget = models.ForeignKey(
        ChatWidget, on_delete=models.CASCADE, related_name="visitor_sessions"
    )
    visitor_id = models.CharField(max_length=64, db_index=True)
    origin = models.CharField(max_length=255, blank=True, default="")
    user_agent = models.TextField(blank=True, default="")
    expires_at = models.DateTimeField()
    last_seen_at = models.DateTimeField(auto_now=True)
    is_blocked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (("widget", "visitor_id"),)

    def __str__(self):
        return f"WidgetVisitorSession(widget={self.widget_id}, visitor={self.visitor_id})"

class ConversationAlertRule(models.Model):
    """
    Define los parámetros que deben cumplirse para levantar una alerta,
    a qué conversaciones o agentes aplica esta regla, y si está activada o no.
    """

    SCOPE_CHOICES = [
        ("all_conversations", "All Conversations"),
        ("selected_agents", "Selected Agents"),
    ]

    NOTIFY_TO_CHOICES = [
        ("all_staff", "All Staff"),
        ("selected_members", "Selected Members"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=50, help_text="Nombre de la regla de alerta")
    trigger = models.TextField(
        help_text="Explicación de los parámetros que deben cumplirse para levantar esta alerta"
    )
    extractions = models.JSONField(
        default=dict,
        blank=True,
        help_text="Los datos que la IA debe extraer de la conversación (ej: Nombre, fecha, problema, etc)",
    )
    scope = models.CharField(
        max_length=20,
        choices=SCOPE_CHOICES,
        default="all_conversations",
        help_text="A qué conversaciones o agentes aplica esta regla",
    )
    enabled = models.BooleanField(
        default=True, help_text="Si esta regla está activada o no"
    )
    notify_to = models.CharField(
        max_length=20,
        choices=NOTIFY_TO_CHOICES,
        default="all_staff",
        help_text="A quién notificar cuando se active esta alerta",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="alert_rules",
        help_text="Organización a la que pertenece esta regla",
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_alert_rules",
        help_text="Usuario que creó esta regla",
    )
    agents = models.ManyToManyField(
        "ai_layers.Agent",
        blank=True,
        related_name="alert_rules",
        help_text="Agentes seleccionados (solo aplica si scope='selected_agents')",
    )
    selected_members = models.ManyToManyField(
        User,
        blank=True,
        related_name="subscribed_alert_rules",
        help_text="Miembros seleccionados para notificar (solo aplica si notify_to='selected_members')",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Conversation Alert Rule"
        verbose_name_plural = "Conversation Alert Rules"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} ({self.organization.name})"

class ConversationAlert(models.Model):
    """
    Define las alertas que han sido detectadas por el sistema.
    Está relacionado a una conversación y a una regla.
    """

    STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("NOTIFIED", "Notified"),
        ("RESOLVED", "Resolved"),
        ("DISMISSED", "Dismissed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(
        max_length=50, help_text="Título de la alerta (creado por la IA)"
    )
    reasoning = models.TextField(
        help_text="Explicación de la IA de por qué se levantó esta alerta"
    )
    extractions = models.JSONField(
        default=dict,
        blank=True,
        help_text="Extracción de datos de la IA: JSON que contiene los datos extraídos de la conversación",
    )
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default="PENDING",
        help_text="Estado de la alerta",
    )
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="alerts",
        help_text="Conversación que generó esta alerta",
    )
    alert_rule = models.ForeignKey(
        ConversationAlertRule,
        on_delete=models.CASCADE,
        related_name="alerts",
        help_text="Regla que generó esta alerta",
    )
    resolved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resolved_alerts",
        help_text="Usuario que resolvió esta alerta",
    )
    dismissed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dismissed_alerts",
        help_text="Usuario que desechó esta alerta",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Conversation Alert"
        verbose_name_plural = "Conversation Alerts"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.title} - {self.alert_rule.name} ({self.status})"

class AlertSubscription(models.Model):
    """
    Suscripciones de usuarios a reglas de alerta.
    Los usuarios suscritos serán los primeros en enterarse de una alerta.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="alert_subscriptions",
        help_text="Usuario suscrito a esta alerta",
    )
    alert_rule = models.ForeignKey(
        ConversationAlertRule,
        on_delete=models.CASCADE,
        related_name="subscriptions",
        help_text="Regla de alerta a la que el usuario se está suscribiendo",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Alert Subscription"
        verbose_name_plural = "Alert Subscriptions"
        unique_together = [["user", "alert_rule"]]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.username} subscribed to {self.alert_rule.name}"

class Tag(models.Model):
    """
    Modelo para etiquetas de conversaciones.
    Cada organización puede tener sus propias tags habilitadas.
    """
    id = models.AutoField(primary_key=True)
    title = models.CharField(max_length=50, help_text="Título de la etiqueta (máximo 50 caracteres)")
    description = models.TextField(blank=True, help_text="Descripción detallada de la etiqueta")
    color = models.CharField(max_length=7, default="#4a9eff", help_text="Color de la etiqueta en formato hexadecimal")
    enabled = models.BooleanField(default=True, help_text="Indica si la etiqueta está habilitada")
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="tags",
        help_text="Organización a la que pertenece esta etiqueta"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Tag"
        verbose_name_plural = "Tags"
        ordering = ["title"]
        unique_together = [["title", "organization"]]

    def __str__(self):
        return f"{self.title} ({self.organization.name})"

class ScheduledConversationTask(models.Model):
    """Durable one-off or recurring agent task that re-enters a conversation as a user message."""

    class ScheduleType(models.TextChoices):
        ONCE = "once", "Once"
        RECURRING = "recurring", "Recurring"

    class Recurrence(models.TextChoices):
        DAILY = "daily", "Daily"
        WEEKLY = "weekly", "Weekly"
        MONTHLY = "monthly", "Monthly"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        CANCELLED = "cancelled", "Cancelled"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="scheduled_tasks",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="scheduled_conversation_tasks",
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="scheduled_conversation_tasks",
    )
    title = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text="Short human-readable label for the scheduled task.",
    )
    instruction_text = models.TextField(
        help_text=(
            "Step-by-step execution plan injected when the schedule fires "
            "(not a natural-language user request)."
        ),
    )
    schedule_type = models.CharField(max_length=16, choices=ScheduleType.choices)
    timezone = models.CharField(
        max_length=50,
        help_text="IANA timezone snapshot used for wall-clock scheduling.",
    )
    run_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="UTC instant for one-off schedules.",
    )
    recurrence = models.CharField(
        max_length=16,
        choices=Recurrence.choices,
        null=True,
        blank=True,
    )
    time_of_day = models.CharField(
        max_length=5,
        null=True,
        blank=True,
        help_text="Local HH:MM for structured recurrence.",
    )
    weekdays = models.JSONField(
        default=list,
        blank=True,
        help_text="Weekdays for weekly recurrence: 0=Mon … 6=Sun.",
    )
    day_of_month = models.PositiveSmallIntegerField(null=True, blank=True)
    cron = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        help_text="Optional 5-field cron in organization timezone.",
    )
    next_run_at = models.DateTimeField(db_index=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    celery_task_id = models.CharField(max_length=255, null=True, blank=True)
    agent_slugs = models.JSONField(default=list, blank=True)
    multiagentic_modality = models.CharField(max_length=32, default="isolated")
    capabilities = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "Optional tool allowlist for execution. Empty means all available tools; "
            "non-empty constrains the scheduled run to those tool names."
        ),
    )
    created_message_id = models.IntegerField(
        null=True,
        blank=True,
        help_text="Last user Message id created when this schedule fired.",
    )
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "next_run_at"]),
            models.Index(fields=["conversation", "status"]),
        ]
        ordering = ["next_run_at"]

    def __str__(self):
        label = (self.title or "").strip() or str(self.id)
        return f"ScheduledConversationTask({label}, {self.schedule_type}, {self.status})"