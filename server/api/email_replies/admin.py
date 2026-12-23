from django.contrib import admin

from .models import EmailThread, EmailThreadConversation


class EmailThreadConversationInline(admin.TabularInline):
    model = EmailThreadConversation
    extra = 0
    raw_id_fields = ("user", "conversation")
    readonly_fields = ("last_inbound_message_id", "created_at")


@admin.register(EmailThread)
class EmailThreadAdmin(admin.ModelAdmin):
    list_display = ("subject", "agent", "organization", "created_by", "created_at")
    search_fields = ("subject", "token")
    raw_id_fields = ("organization", "agent", "created_by", "source_conversation")
    readonly_fields = ("token", "created_at")
    inlines = [EmailThreadConversationInline]
