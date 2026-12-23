import secrets
import uuid

from django.contrib.auth.models import User
from django.db import models


def _new_reply_token() -> str:
    return secrets.token_hex(12)


class EmailThread(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token = models.CharField(max_length=32, unique=True, default=_new_reply_token)
    organization = models.ForeignKey(
        "authenticate.Organization", on_delete=models.CASCADE, related_name="email_threads"
    )
    agent = models.ForeignKey(
        "ai_layers.Agent", on_delete=models.CASCADE, related_name="email_threads"
    )
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    source_conversation = models.ForeignKey(
        "messaging.Conversation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    subject = models.CharField(max_length=255)
    body_text = models.TextField(blank=True, default="")
    recipient_user_ids = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.subject} ({self.agent_id})"


class EmailThreadConversation(models.Model):
    thread = models.ForeignKey(
        EmailThread, on_delete=models.CASCADE, related_name="conversations"
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    conversation = models.OneToOneField(
        "messaging.Conversation",
        on_delete=models.CASCADE,
        related_name="email_thread_link",
    )
    last_inbound_message_id = models.CharField(max_length=998, blank=True, default="")
    references = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["thread", "user"], name="email_thread_conversation_unique_user"
            )
        ]
