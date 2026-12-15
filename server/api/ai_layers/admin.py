from django.contrib import admin, messages
from django.http import HttpRequest, HttpResponseRedirect
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django import forms
from django.db.models import Q
from .models import Agent, LanguageModel, LanguageModelList, LanguageModelListMembership, AgentSession, MCPClient
from api.authenticate.services import FeatureFlagService
from api.authenticate.models import Organization
from api.messaging.models import ChatWidget
import json

class AgentAdminForm(forms.ModelForm):
    class Meta:
        model = Agent
        fields = "__all__"
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = kwargs.pop('request', None)
        if request and request.user:
            user = request.user
            user_org = None
            if hasattr(user, 'profile') and user.profile.organization:
                user_org = user.profile.organization
            
            has_admin_flag, _ = FeatureFlagService.is_feature_enabled(
                "edit-organization-agent",
                organization=user_org,
                user=user
            )
            
            if not has_admin_flag:
                self.fields['organization'].widget = forms.HiddenInput()
                self.fields['organization'].required = False
            else:
                if user_org:
                    self.fields['organization'].queryset = Organization.objects.filter(
                        Q(id=user_org.id) | Q(owner=user)
                    )
                else:
                    self.fields['organization'].queryset = Organization.objects.filter(owner=user)
    
    def save(self, commit=True):
        instance = super().save(commit=False)
        request = getattr(self, 'request', None)
        if request and request.user:
            user = request.user
            has_admin_flag, _ = FeatureFlagService.is_feature_enabled(
                "edit-organization-agent",
                user=user
            )
            
            if not instance.organization and not has_admin_flag:
                instance.user = user
            elif instance.organization:
                if not instance.user:
                    instance.user = user
        
        if commit:
            instance.save()
        return instance

@admin.register(Agent)
class AgentAdmin(admin.ModelAdmin):
    form = AgentAdminForm
    list_display = ("name", "slug", "agent_kind", "user", "organization", "is_public", "has_description", "generate_widget_link")
    search_fields = ("name", "slug", "user__username", "organization__name", "description")
    list_filter = ("agent_kind", "is_public", "organization", "user")
    actions = ["fill_empty_descriptions"]
    
    fieldsets = (
        ("Basic Information", {
            "fields": ("name", "icon", "slug", "agent_kind", "user", "organization")
        }),
        ("Model Configuration", {
            "fields": ("model_provider", "model_slug", "llm", "reasoning_level", "max_tokens")
        }),
        ("Agent Behavior", {
            "fields": (
                "system_prompt",
                "act_as",
                "description",
                "salute",
                "conversation_title_prompt",
            )
        }),
        ("Appearance", {
            "fields": ("profile_picture_url", "profile_picture_src", "default_voice")
        }),
        ("Settings", {
            "fields": ("is_public", "default", "pre_approved_tools")
        }),
    )
    
    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        form.request = request
        return form
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        user = request.user
        
        if user.is_superuser:
            return qs
        
        user_org = None
        if hasattr(user, 'profile') and user.profile.organization:
            user_org = user.profile.organization
        
        if user_org:
            return qs.filter(Q(user=user) | Q(organization=user_org))
        else:
            return qs.filter(user=user)
    
    def has_change_permission(self, request, obj=None):
        if obj is None:
            return super().has_change_permission(request, obj)
        
        user = request.user
        
        if user.is_superuser:
            return True
        
        user_org = None
        if hasattr(user, 'profile') and user.profile.organization:
            user_org = user.profile.organization
        
        has_admin_flag, _ = FeatureFlagService.is_feature_enabled(
            "edit-organization-agent",
            organization=user_org,
            user=user
        )
        
        if obj.user == user:
            return True
        
        if has_admin_flag and obj.organization == user_org:
            return True
        
        return False
    
    def has_delete_permission(self, request, obj=None):
        return self.has_change_permission(request, obj)
    
    def generate_widget_link(self, obj):
        """Generate a link to create a chat widget for this agent"""
        if not obj.id:
            return "-"
        
        request = getattr(self, '_request', None)
        if not request:
            return "-"
        
        user = request.user
        user_org = None
        if hasattr(user, 'profile') and user.profile.organization:
            user_org = user.profile.organization
        
        has_admin_flag, _ = FeatureFlagService.is_feature_enabled(
            "edit-organization-agent",
            organization=user_org,
            user=user
        )
        
        can_edit = (obj.user == user) or (has_admin_flag and obj.organization == user_org)
        
        if not can_edit:
            return "-"
        
        existing_widget = ChatWidget.objects.filter(agent=obj).first()
        if existing_widget:
            widget_url = reverse('admin:messaging_chatwidget_change', args=[existing_widget.id])
            return format_html(
                '<a href="{}">View Widget</a>',
                widget_url
            )
        
        create_url = reverse('admin:messaging_chatwidget_add')
        return format_html(
            '<a href="{}?agent={}">Create Widget</a>',
            create_url,
            obj.id
        )
    
    generate_widget_link.short_description = "Chat Widget"

    @admin.display(description="Description", boolean=True)
    def has_description(self, obj):
        return bool((obj.description or "").strip())

    @admin.action(description="Fill empty descriptions (LLM, billed to org)")
    def fill_empty_descriptions(self, request, queryset):
        from api.ai_layers.agent_description import fill_empty_agent_description

        filled = 0
        skipped = 0
        errors = 0
        qs = queryset.select_related("organization", "user")
        for agent in qs:
            if (agent.description or "").strip():
                skipped += 1
                continue
            try:
                result = fill_empty_agent_description(
                    agent,
                    billing_user_id=request.user.id,
                )
            except Exception as exc:
                errors += 1
                self.message_user(
                    request,
                    f"{agent.slug}: {exc}",
                    level=messages.ERROR,
                )
                continue
            if result:
                filled += 1
            else:
                skipped += 1

        level = messages.SUCCESS if filled and not errors else messages.WARNING
        self.message_user(
            request,
            f"Descriptions: {filled} filled, {skipped} skipped, {errors} errors. "
            "LLM cost registered against each agent's organization.",
            level=level,
        )

    def changelist_view(self, request, extra_context=None):
        self._request = request
        return super().changelist_view(request, extra_context)
    
    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        self._request = request
        return super().changeform_view(request, object_id, form_url, extra_context)

@admin.register(AgentSession)
class AgentSessionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "task_type",
        "conversation",
        "agent_index",
        "iterations",
        "tool_calls_count",
        "started_at",
        "ended_at",
    )
    list_filter = ("task_type",)
    search_fields = ("conversation__id",)
    readonly_fields = (
        "id",
        "task_type",
        "conversation",
        "user_message",
        "assistant_message",
        "inputs_pretty",
        "outputs_pretty",
        "iterations",
        "tool_calls_count",
        "total_duration",
        "agent_index",
        "started_at",
        "ended_at",
        "dismissed_at",
    )

    fieldsets = (
        (
            "Execution",
            {
                "fields": (
                    "id",
                    "task_type",
                    "conversation",
                    "agent_index",
                    "iterations",
                    "tool_calls_count",
                    "total_duration",
                    "started_at",
                    "ended_at",
                    "dismissed_at",
                )
            },
        ),
        ("Message linkage", {"fields": ("user_message", "assistant_message")}),
        ("Inputs", {"fields": ("inputs_pretty",)}),
        ("Outputs", {"fields": ("outputs_pretty",)}),
    )

    def _pretty_json(self, data) -> str:
        try:
            return json.dumps(
                data if data is not None else {},
                indent=2,
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            )
        except Exception:
            return json.dumps({"error": "Failed to render JSON"}, indent=2)

    def _copy_button(self, textarea_id: str, label: str) -> str:
        return format_html(
            (
                "<button type=\"button\" class=\"button\" "
                "onclick=\"(function(){{"
                "var el=document.getElementById('{tid}');"
                "if(!el) return;"
                "el.focus(); el.select();"
                "try{{document.execCommand('copy');}}catch(e){{}}"
                "}})()\">{label}</button>"
            ),
            tid=textarea_id,
            label=label,
        )

    @admin.display(description="Inputs")
    def inputs_pretty(self, obj: AgentSession):
        inputs = obj.inputs or {}
        agent = inputs.get("agent") or {}
        model = inputs.get("model") or {}
        tool_names = inputs.get("tool_names") or []
        user_inputs = inputs.get("user_inputs") or []
        prev_messages = inputs.get("prev_messages") or []

        textarea_id = f"agentsession_inputs_{obj.pk}"
        pretty = self._pretty_json(inputs)

        summary_html = format_html(
            """
            <table style="width: 100%; max-width: 1000px;">
              <tbody>
                <tr><th style="text-align:left; width: 220px;">Agent</th><td>{agent_name} ({agent_slug})</td></tr>
                <tr><th style="text-align:left;">Model</th><td>{model_slug} ({provider})</td></tr>
                <tr><th style="text-align:left;">Tool names</th><td>{tools}</td></tr>
                <tr><th style="text-align:left;">User inputs</th><td>{user_inputs_count}</td></tr>
                <tr><th style="text-align:left;">Prev messages</th><td>{prev_messages_count}</td></tr>
                <tr><th style="text-align:left;">Max iterations</th><td>{max_iterations}</td></tr>
                <tr><th style="text-align:left;">Modality</th><td>{modality}</td></tr>
              </tbody>
            </table>
            """,
            agent_name=agent.get("name") or "-",
            agent_slug=agent.get("slug") or "-",
            model_slug=model.get("slug") or "-",
            provider=model.get("provider") or "-",
            tools=", ".join(tool_names) if tool_names else "-",
            user_inputs_count=len(user_inputs),
            prev_messages_count=len(prev_messages),
            max_iterations=inputs.get("max_iterations", "-"),
            modality=inputs.get("multiagentic_modality", "-"),
        )

        return format_html(
            """
            <div style="display:flex; align-items:center; gap:8px; margin: 8px 0;">
              {copy_btn}
              <span style="opacity:0.7;">{chars} chars</span>
            </div>
            <details open style="margin: 6px 0 10px 0;">
              <summary style="cursor:pointer;">Summary</summary>
              <div style="margin-top: 8px;">{summary}</div>
            </details>
            <details style="margin: 6px 0 0 0;">
              <summary style="cursor:pointer;">Raw JSON</summary>
              <div style="margin-top: 8px;">
                <textarea id="{tid}" readonly
                  style="width: 100%; min-height: 320px; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', 'Courier New', monospace;"
                >{json_text}</textarea>
              </div>
            </details>
            """,
            copy_btn=self._copy_button(textarea_id, "Copy inputs JSON"),
            chars=len(pretty),
            summary=summary_html,
            tid=textarea_id,
            json_text=pretty,
        )

    @admin.display(description="Outputs")
    def outputs_pretty(self, obj: AgentSession):
        outputs = obj.outputs or {}
        output_val = outputs.get("output") or {}
        status = outputs.get("status") or "-"
        error = outputs.get("error") or None
        usage = outputs.get("usage") or {}

        textarea_id = f"agentsession_outputs_{obj.pk}"
        pretty = self._pretty_json(outputs)

        preview = None
        if isinstance(output_val, dict):
            if output_val.get("type") == "string":
                preview = output_val.get("value")
            elif output_val.get("type") == "json":
                preview = self._pretty_json(output_val.get("value"))
        if isinstance(preview, str) and len(preview) > 800:
            preview = preview[:800] + "\n…"

        summary_html = format_html(
            """
            <table style="width: 100%; max-width: 1000px;">
              <tbody>
                <tr><th style="text-align:left; width: 220px;">Status</th><td>{status}</td></tr>
                <tr><th style="text-align:left;">Prompt tokens</th><td>{pt}</td></tr>
                <tr><th style="text-align:left;">Completion tokens</th><td>{ct}</td></tr>
                <tr><th style="text-align:left;">Total tokens</th><td>{tt}</td></tr>
                <tr><th style="text-align:left;">Has error</th><td>{has_error}</td></tr>
              </tbody>
            </table>
            """,
            status=status,
            pt=usage.get("prompt_tokens", 0),
            ct=usage.get("completion_tokens", 0),
            tt=usage.get("total_tokens", 0),
            has_error="yes" if error else "no",
        )

        error_block = ""
        if error:
            error_pretty = self._pretty_json(error)
            error_block = format_html(
                """
                <details open style="margin: 10px 0;">
                  <summary style="cursor:pointer;">Error</summary>
                  <pre style="margin-top:8px; white-space: pre-wrap;">{e}</pre>
                </details>
                """,
                e=error_pretty,
            )

        preview_block = ""
        if preview:
            preview_block = format_html(
                """
                <details open style="margin: 10px 0;">
                  <summary style="cursor:pointer;">Output preview</summary>
                  <pre style="margin-top:8px; white-space: pre-wrap;">{p}</pre>
                </details>
                """,
                p=preview,
            )

        return format_html(
            """
            <div style="display:flex; align-items:center; gap:8px; margin: 8px 0;">
              {copy_btn}
              <span style="opacity:0.7;">{chars} chars</span>
            </div>
            <details open style="margin: 6px 0 10px 0;">
              <summary style="cursor:pointer;">Summary</summary>
              <div style="margin-top: 8px;">{summary}</div>
              {preview}
              {error_block}
            </details>
            <details style="margin: 6px 0 0 0;">
              <summary style="cursor:pointer;">Raw JSON</summary>
              <div style="margin-top: 8px;">
                <textarea id="{tid}" readonly
                  style="width: 100%; min-height: 320px; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', 'Courier New', monospace;"
                >{json_text}</textarea>
              </div>
            </details>
            """,
            copy_btn=self._copy_button(textarea_id, "Copy outputs JSON"),
            chars=len(pretty),
            summary=summary_html,
            preview=preview_block,
            error_block=mark_safe(error_block) if error_block else "",
            tid=textarea_id,
            json_text=pretty,
        )

def _parse_price(raw: str) -> tuple[float, int]:
    """Parse '21.00 USD / 1000000' → (21.0, 1000000)."""
    try:
        price_part, tokens_part = raw.split("/")
        price = float(price_part.strip().replace(" USD", "").strip())
        tokens = int(tokens_part.strip())
        return price, tokens
    except Exception:
        return 0.0, 1_000_000

class LanguageModelAdminForm(forms.ModelForm):
    text_prompt_price = forms.DecimalField(
        label="Prompt price (USD)",
        min_value=0,
        decimal_places=6,
        widget=forms.NumberInput(attrs={"step": "0.000001", "style": "width: 140px;"}),
        help_text="Cost in USD for the token batch below.",
    )
    text_prompt_tokens = forms.IntegerField(
        label="per tokens",
        min_value=1,
        initial=1_000_000,
        widget=forms.NumberInput(attrs={"style": "width: 120px;"}),
        help_text="Token batch size (usually 1 000 000).",
    )
    text_output_price = forms.DecimalField(
        label="Output price (USD)",
        min_value=0,
        decimal_places=6,
        widget=forms.NumberInput(attrs={"step": "0.000001", "style": "width: 140px;"}),
        help_text="Cost in USD for the token batch below.",
    )
    text_output_tokens = forms.IntegerField(
        label="per tokens",
        min_value=1,
        initial=1_000_000,
        widget=forms.NumberInput(attrs={"style": "width: 120px;"}),
        help_text="Token batch size (usually 1 000 000).",
    )

    class Meta:
        model = LanguageModel
        fields = "__all__"
        exclude = ("pricing", "lists")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            pricing = self.instance.pricing or {}
            text = pricing.get("text", {})
            p_price, p_tokens = _parse_price(text.get("prompt", "0 USD / 1000000"))
            o_price, o_tokens = _parse_price(text.get("output", "0 USD / 1000000"))
            self.fields["text_prompt_price"].initial = p_price
            self.fields["text_prompt_tokens"].initial = p_tokens
            self.fields["text_output_price"].initial = o_price
            self.fields["text_output_tokens"].initial = o_tokens

    def save(self, commit=True):
        instance = super().save(commit=False)
        p_price = self.cleaned_data["text_prompt_price"]
        p_tokens = self.cleaned_data["text_prompt_tokens"]
        o_price = self.cleaned_data["text_output_price"]
        o_tokens = self.cleaned_data["text_output_tokens"]
        instance.pricing = {
            "text": {
                "prompt": f"{float(p_price):.2f} USD / {p_tokens}",
                "output": f"{float(o_price):.2f} USD / {o_tokens}",
            }
        }
        if commit:
            instance.save()
        return instance

class LanguageModelListMembershipInline(admin.TabularInline):
    model = LanguageModelListMembership
    extra = 0


@admin.register(LanguageModelList)
class LanguageModelListAdmin(admin.ModelAdmin):
    list_display = ("slug", "name")
    search_fields = ("slug", "name")
    inlines = [LanguageModelListMembershipInline]


@admin.register(LanguageModel)
class LanguageModelAdmin(admin.ModelAdmin):
    form = LanguageModelAdminForm
    change_list_template = "admin/ai_layers/languagemodel/change_list.html"
    list_display = (
        "name",
        "slug",
        "pricing_table",
        "context_window",
        "provider",
        "created_at",
        "updated_at",
    )
    search_fields = ("name", "slug", "provider__name")
    list_filter = ("provider", "lists")
    readonly_fields = ("pricing_table",)
    inlines = [LanguageModelListMembershipInline]

    def get_urls(self):
        urls = super().get_urls()
        info = self.opts.app_label, self.opts.model_name
        custom = [
            path(
                "sync-models/",
                self.admin_site.admin_view(self.sync_models_view),
                name="%s_%s_sync_models" % info,
            ),
        ]
        return custom + urls

    def sync_models_view(self, request: HttpRequest) -> HttpResponseRedirect:
        from .actions import sync_language_models_and_agents

        changelist_url = reverse(
            "admin:%s_%s_changelist" % (self.opts.app_label, self.opts.model_name)
        )
        if request.method != "POST":
            return HttpResponseRedirect(changelist_url)
        if not self.has_change_permission(request):
            self.message_user(request, "Permission denied.", level=messages.ERROR)
            return HttpResponseRedirect(changelist_url)

        result = sync_language_models_and_agents()
        if result["model_slug"]:
            agent_note = (
                f"{result['assigned']} agent(s) with no model now use "
                f"{result['model_slug']}."
            )
        else:
            agent_note = "No default-list model was available for agents."
        self.message_user(
            request,
            (
                f"Synced language models. Removed {result['removed']} "
                f"not listed in code. {agent_note}"
            ),
        )
        return HttpResponseRedirect(changelist_url)

    fieldsets = (
        ("Model", {
            "fields": ("provider", "name", "slug", "is_reasoning_model", "reasoning_levels"),
        }),
        ("Pricing", {
            "description": (
                "Set the cost per token batch. "
                "Use the same units as the provider's official pricing page."
            ),
            "fields": ("pricing_table",),
        }),
        ("Prompt tokens", {
            "fields": (("text_prompt_price", "text_prompt_tokens"),),
            "classes": ("collapse",) if False else (),
        }),
        ("Output tokens", {
            "fields": (("text_output_price", "text_output_tokens"),),
        }),
    )

    def pricing_table(self, obj):
        if not obj or not obj.pk:
            return "—"
        try:
            text = obj.pricing.get("text", {})
            p_price, p_tokens = _parse_price(text.get("prompt", "0 USD / 1000000"))
            o_price, o_tokens = _parse_price(text.get("output", "0 USD / 1000000"))
        except Exception:
            return mark_safe("<span style='color:red'>Invalid pricing JSON</span>")

        return mark_safe(f"""
            <table style="border-collapse:collapse; font-size:13px; min-width:320px;">
              <thead>
                <tr>
                  <th style="text-align:left; padding:6px 16px 6px 0; border-bottom:1px solid #444; color:#aaa; font-weight:600;">Direction</th>
                  <th style="text-align:right; padding:6px 16px 6px 0; border-bottom:1px solid #444; color:#aaa; font-weight:600;">USD</th>
                  <th style="text-align:right; padding:6px 0; border-bottom:1px solid #444; color:#aaa; font-weight:600;">per N tokens</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td style="padding:6px 16px 6px 0;">Prompt</td>
                  <td style="padding:6px 16px 6px 0; text-align:right; font-family:monospace;">${p_price:.4f}</td>
                  <td style="padding:6px 0; text-align:right; font-family:monospace;">{p_tokens:,}</td>
                </tr>
                <tr>
                  <td style="padding:6px 16px 6px 0;">Output</td>
                  <td style="padding:6px 16px 6px 0; text-align:right; font-family:monospace;">${o_price:.4f}</td>
                  <td style="padding:6px 0; text-align:right; font-family:monospace;">{o_tokens:,}</td>
                </tr>
                <tr style="border-top:1px solid #444;">
                  <td style="padding:6px 16px 6px 0; color:#aaa; font-size:11px;" colspan="3">
                    Effective: prompt ${p_price / p_tokens * 1_000_000:.4f} / 1M · output ${o_price / o_tokens * 1_000_000:.4f} / 1M
                  </td>
                </tr>
              </tbody>
            </table>
        """)

    pricing_table.short_description = "Current pricing"

@admin.register(MCPClient)
class MCPClientAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "organization", "revoked", "last_used_at", "created_at")
    list_filter = ("revoked", "organization")
    search_fields = ("name", "user__username", "key")
    readonly_fields = ("key", "last_used_at", "created_at", "updated_at")
    filter_horizontal = ("allowed_agents",)
    fields = (
        "name",
        "user",
        "organization",
        "key",
        "revoked",
        "allowed_agents",
        "allowed_tool_names",
        "scopes",
        "last_used_at",
        "created_at",
        "updated_at",
    )
