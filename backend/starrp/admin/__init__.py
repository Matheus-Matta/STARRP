"""Admin do Django para a plataforma (superusuário).

Todas as models são registradas com um admin genérico: busca por nome/código,
filtro por conta e somente-leitura nas tabelas de razão (movimentos, eventos).
Quem precisar de tela específica cria uma classe aqui e a registra antes do laço.
As models com histórico (models/history.py) ganham o botão "Histórico" do simple_history;
as tabelas Historical* não têm tela própria (são vistas por esse botão).
"""
import re
from datetime import timedelta

from django import forms
from django.apps import apps
from django.contrib import admin
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm
from django.db import models
from django.utils import timezone
from django.utils.html import format_html
from simple_history.admin import SimpleHistoryAdmin

from starrp.admin.form_layout import semantic_fieldsets
from starrp.admin.labels import apply_admin_labels
from starrp.models import (
    Account, CosmosUsage, MasterAction, Module, Permission, Plan, PriceSourceToken, PriceUsage, PublicApiKey, PublicLead,
    Role, SeoCredential,
    SeoUsage, Store, Subscription,
)
from starrp.services import plans as plan_service
from starrp.services.access_catalog import AREAS, permission_rows
from starrp.services.cosmos import usage
from starrp.services.market import sources as price_sources
from starrp.services.seo import keywords as seo_keywords

READ_ONLY = {
    "stockmovement", "syncevent", "auditlog", "idempotencyrecord", "commission", "cosmosusage",
    "integrationwebhookevent",
}
SEARCHABLE = ("name", "code", "sku", "number", "document", "description", "key", "access_key")

apply_admin_labels()


class StarrpAdmin(admin.ModelAdmin):
    list_per_page = 50
    save_on_top = False
    # Evita a transição depreciada do Django 5 e já normaliza URLs sem esquema
    # como HTTPS nos formulários administrativos.
    formfield_overrides = {models.URLField: {"assume_scheme": "https"}}

    def __init__(self, model, admin_site):
        names = [f.name for f in model._meta.fields]
        self.list_display = [n for n in ("__str__", "account", "store", "status", "is_active", "created_at") if
                             n == "__str__" or n in names]
        self.search_fields = [n for n in SEARCHABLE if n in names]
        self.list_filter = [n for n in ("status", "is_active", "kind") if n in names]
        super().__init__(model, admin_site)

    def get_queryset(self, request):
        manager = getattr(self.model, "all_objects", self.model._default_manager)
        return manager.all()

    def get_fieldsets(self, request, obj=None):
        """Seções úteis também para as models registradas genericamente."""
        if self.fieldsets:
            return super().get_fieldsets(request, obj)
        return semantic_fieldsets(self.model, self.get_fields(request, obj))

    def get_autocomplete_fields(self, request):
        """Relações mostram o nome e pesquisam por texto; o UUID fica interno."""
        fields = []
        for field in self.model._meta.fields:
            if not field.many_to_one or field.remote_field.parent_link:
                continue
            related_admin = self.admin_site._registry.get(field.remote_field.model)
            if related_admin and related_admin.get_search_fields(request):
                fields.append(field.name)
        return tuple(fields)

    def has_change_permission(self, request, obj=None):
        return self.model._meta.model_name not in READ_ONLY and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return self.model._meta.model_name not in READ_ONLY and super().has_delete_permission(request, obj)


class StarrpHistoryAdmin(SimpleHistoryAdmin, StarrpAdmin):
    """O admin genérico + o botão "Histórico" (quem mudou o quê, com a versão de cada vez)."""


class PermissionCheckboxWidget(forms.CheckboxSelectMultiple):
    pass


class RoleAdminForm(forms.ModelForm):
    """Permissões sempre visíveis, agrupadas e traduzidas; sem seletor múltiplo oculto."""

    class Meta:
        model = Role
        fields = "__all__"
        widgets = {"permissions": PermissionCheckboxWidget}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["permissions"]
        area_labels = {code: label for code, label, _module in AREAS}
        permission_labels = {code: label for code, label, _area, _module, _order in permission_rows()}
        permissions = list(Permission.objects.order_by("sort_order", "name"))
        grouped = []
        for area, _label, _module in AREAS:
            choices = [
                (permission.pk, permission_labels.get(permission.code, permission.name))
                for permission in permissions if permission.group == area
            ]
            if choices:
                grouped.append((area_labels[area], choices))
        remaining = [
            (permission.pk, permission_labels.get(permission.code, permission.name))
            for permission in permissions if permission.group not in area_labels
        ]
        if remaining:
            grouped.append(("Outras permissões", remaining))
        field.label = "O que este perfil pode fazer"
        field.help_text = ("Marque as ações liberadas. “Ver” permite consultar; “criar”, “editar” e “excluir” valem "
                           "para o cadastro; “executar ações” libera as ações da tela.")
        getattr(field.widget, "widget", field.widget).attrs["class"] = "permission-checklist"  # o de dentro do "+"
        field.widget.choices = grouped


@admin.register(Role)
class RoleAdmin(StarrpHistoryAdmin):
    form = RoleAdminForm


class CosmosUsageInline(admin.TabularInline):
    """Consumo da Cosmos dia a dia (últimos 31), dentro da conta. Só leitura: quem soma é o sistema."""

    model = CosmosUsage
    extra = 0
    can_delete = False
    fields = readonly_fields = ("day", "requests", "prompt_tokens", "cached_tokens", "completion_tokens", "total_tokens")
    ordering = ("-day",)
    max_num = 0
    verbose_name_plural = "Consumo da Cosmos (últimos 31 dias)"

    def get_queryset(self, request):
        return super().get_queryset(request).filter(day__gte=timezone.localdate() - timedelta(days=30))


class PriceUsageInline(admin.TabularInline):
    """Consultas às fontes de preço com chave, por mês. Só leitura: quem soma é o sistema."""

    model = PriceUsage
    extra = 0
    can_delete = False
    fields = readonly_fields = ("month", "source", "requests")
    max_num = 0


class PriceTokenForm(forms.ModelForm):
    """A chave nunca volta para a tela: em branco mantém a que já está gravada."""

    token = forms.CharField(label="Chave", required=False, max_length=255, help_text="Em branco mantém a atual.",
                            widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}))

    class Meta:
        model = PriceSourceToken
        fields = ("source", "token", "option")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["token"] = ""

    def clean_token(self):
        value = self.cleaned_data["token"]
        if value:
            return value
        if self.instance.pk:
            return self.instance.token
        raise forms.ValidationError("Informe a chave.")


class PriceTokenInline(admin.TabularInline):
    model = PriceSourceToken
    form = PriceTokenForm
    extra = 0
    fields = ("source", "token", "option", "ending")
    readonly_fields = ("ending",)

    @admin.display(description="Termina em")
    def ending(self, obj):
        return f"••••{obj.token[-4:]}" if obj.pk else "—"


class SeoUsageInline(admin.TabularInline):
    """Consultas de palavras-chave por mês. Só leitura: quem soma é o sistema."""

    model = SeoUsage
    extra = 0
    can_delete = False
    fields = readonly_fields = ("month", "requests")
    max_num = 0


class SeoCredentialForm(forms.ModelForm):
    """Os segredos nunca voltam para a tela: em branco mantém o que já está gravado."""

    SECRETS = ("client_secret", "refresh_token", "developer_token")
    client_secret = forms.CharField(label="OAuth client secret", required=False, max_length=255, help_text="Em branco mantém o atual.",
                                    widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}))
    refresh_token = forms.CharField(label="Refresh token", required=False, max_length=512, help_text="Em branco mantém o atual.",
                                    widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}))
    developer_token = forms.CharField(label="Developer token", required=False, max_length=255,
                                      help_text="Só para projeto antigo. Em branco mantém o atual.",
                                      widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}))

    class Meta:
        model = SeoCredential
        fields = ("client_id", "client_secret", "refresh_token", "customer_id", "login_customer_id", "developer_token")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in self.SECRETS:
            self.initial[name] = ""

    def clean(self):
        data = super().clean()
        for name in self.SECRETS:
            if not data.get(name):
                data[name] = getattr(self.instance, name, "") if self.instance.pk else ""
                if name != "developer_token" and not data[name] and data.get("client_id"):
                    self.add_error(name, "Informe este campo.")
        return data


class SeoCredentialInline(admin.StackedInline):
    model = SeoCredential
    form = SeoCredentialForm
    extra = 0
    max_num = 1
    verbose_name_plural = "Credencial própria da busca de palavras-chave (SEO), no lugar da global do .env"


class AccountAdminForm(forms.ModelForm):
    extra_modules = forms.MultipleChoiceField(
        label="Módulos liberados além do plano", required=False, widget=forms.CheckboxSelectMultiple,
        choices=[choice for choice in Module.choices if choice[0] != Module.BASE])
    price_sources = forms.CharField(
        label="Fontes de preço, em ordem", required=False, widget=forms.Textarea(attrs={"rows": 5, "cols": 30}),
        help_text="Uma por linha: a ordem é a fila de execução. A pesquisa da equipe (manual) é sempre ativa e não precisa estar aqui. "
                  "Opções: " + ", ".join(price_sources.SOURCES))

    cosmos_api_key = forms.CharField(
        label="Chave própria da OpenAI", required=False, max_length=255,
        help_text="Em branco mantém a atual. Vazia = a chave da plataforma. Para tirar a chave própria, marque abaixo.",
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}))
    cosmos_api_key_clear = forms.BooleanField(label="Tirar a chave própria (voltar à da plataforma)", required=False)
    master_actions = forms.MultipleChoiceField(
        label="Ações personalizadas (conta master)", required=False, widget=forms.CheckboxSelectMultiple,
        choices=MasterAction.choices, help_text="Só valem na conta master. A mensalidade precisa da filial padrão.")

    class Meta:
        model = Account
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "master_store" in self.fields:  # só as filiais DESTA conta
            self.fields["master_store"].queryset = Store.all_objects.filter(
                account_id=self.instance.pk, deleted_at__isnull=True) if self.instance.pk else Store.all_objects.none()
        chosen = self.initial.get("price_sources") or []
        self.initial["price_sources"] = "\n".join(chosen) if isinstance(chosen, list) else chosen
        self.initial["cosmos_api_key"] = ""

    def clean_cosmos_api_key(self):
        value = (self.cleaned_data.get("cosmos_api_key") or "").strip()
        if self.data.get("cosmos_api_key_clear"):
            return ""
        return value or (self.instance.cosmos_api_key if self.instance.pk else "")

    def clean(self):
        data = super().clean()
        if data.get("is_master"):
            other = Account.objects.filter(is_master=True).exclude(pk=self.instance.pk).first()
            if other:
                self.add_error("is_master", f"A conta master já é \"{other.name}\". Desmarque lá primeiro.")
            if MasterAction.SUBSCRIPTION_RECEIVABLE in (data.get("master_actions") or []) and not data.get("master_store"):
                self.add_error("master_store", "Escolha a filial onde a mensalidade é lançada.")
        elif data.get("master_actions"):
            self.add_error("master_actions", "Ações personalizadas só na conta master.")
        return data

    def clean_master_lead_emails(self):
        from django.core.validators import validate_email

        value = self.cleaned_data.get("master_lead_emails") or ""
        typed = [part.strip() for part in re.split(r"[\s,;]+", value) if part.strip()]
        wrong = []
        for address in typed:
            try:
                validate_email(address)
            except forms.ValidationError:
                wrong.append(address)
        if wrong:
            raise forms.ValidationError(f"E-mail inválido: {', '.join(wrong)}.")
        return "\n".join(dict.fromkeys(typed))

    def clean_price_sources(self):
        keys = [line.strip() for line in self.cleaned_data["price_sources"].splitlines() if line.strip()]
        unknown = [key for key in keys if key not in price_sources.SOURCES]
        if unknown:
            raise forms.ValidationError(f"Fonte desconhecida: {', '.join(unknown)}.")
        return list(dict.fromkeys(["manual", *keys]))


def _tokens(value):
    return f"{value:,}".replace(",", ".")


class PlanAdminForm(forms.ModelForm):
    modules = forms.MultipleChoiceField(
        label="Módulos incluídos", required=False, widget=forms.CheckboxSelectMultiple,
        choices=[("*", "TODOS (plano Master: inclusive os módulos que vierem depois)"),
                 *[choice for choice in Module.choices if choice[0] != Module.BASE]],
        help_text="O básico (PDV, vendas, produtos, clientes e fiscal) vem em todo plano.")

    class Meta:
        model = Plan
        fields = "__all__"


@admin.register(Plan)
class PlanAdmin(StarrpHistoryAdmin):
    """Planos da plataforma: preço, módulos, limites de cadastro e de consumo. Trocar o plano de uma conta (na
    assinatura dela) aplica na hora os módulos e os limites de consumo."""

    form = PlanAdminForm
    list_display = ("name", "code", "monthly_price", "max_stores", "max_users", "max_products", "is_public", "is_active",
                    "accounts")
    list_filter = ("is_active", "is_public")
    search_fields = ("name", "code")
    fieldsets = (
        ("Plano", {"fields": ("name", "code", "description", "features", "is_active", "is_public", "is_featured",
                              "sort_order")}),
        ("Preço", {"fields": ("monthly_price", "yearly_price", "setup_price", "trial_days")}),
        ("Módulos", {"fields": ("modules",)}),
        ("Limites de cadastro (0 = sem limite)", {"fields": ("max_stores", "max_users", "max_products", "max_customers"),
                                                "description": "PDV não tem limite próprio: um terminal por usuário."}),
        ("Limites de consumo — copiados para a conta ao entrar no plano (0 = sem limite)", {
            "fields": ("cosmos_daily_tokens", "cosmos_weekly_tokens", "cosmos_monthly_tokens", "price_monthly_requests",
                       "seo_monthly_requests")}),
    )

    def get_fieldsets(self, request, obj=None):
        return self.fieldsets

    @admin.display(description="Contas")
    def accounts(self, obj):
        return obj.subscriptions.count()


class SubscriptionInline(admin.StackedInline):
    """O plano da conta. Trocar aqui aplica na hora: módulos e limites de consumo do plano novo."""

    model = Subscription
    extra = 0
    max_num = 1
    can_delete = False
    fields = ("plan", "status", "trial_ends_at", "current_period_start", "current_period_end")
    verbose_name = "Assinatura (plano)"
    verbose_name_plural = "Assinatura (plano): trocar aqui aplica os módulos e os limites do plano"


class PublicApiKeyForm(forms.ModelForm):
    class Meta:
        model = PublicApiKey
        fields = "__all__"

    def clean_token(self):
        import re

        value = (self.cleaned_data.get("token") or "").strip()
        if value and not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", value):
            raise forms.ValidationError("De 8 a 64 caracteres: letras, números, - ou _.")
        return value

    def clean_allowed_origins(self):
        lines = [line.strip().rstrip("/") for line in self.cleaned_data["allowed_origins"].splitlines() if line.strip()]
        wrong = [line for line in lines if not line.startswith(("https://", "http://localhost", "http://127.0.0.1"))]
        if wrong:
            raise forms.ValidationError(f"Use o endereço completo com https:// ({', '.join(wrong)}).")
        if not lines:
            raise forms.ValidationError("Informe ao menos um domínio.")
        return "\n".join(lines)


@admin.register(PublicApiKey)
class PublicApiKeyAdmin(StarrpAdmin):
    """Chave pública da landing page: lê os planos (GET /api/v1/public/plans/) só dos domínios cadastrados."""

    list_display = ("name", "token", "is_active", "created_at")
    readonly_fields = ("how_to_use",)
    fields = ("name", "token", "allowed_origins", "is_active", "how_to_use")
    form = PublicApiKeyForm

    def get_fieldsets(self, request, obj=None):
        return [(None, {"fields": self.fields})]

    @admin.display(description="Como usar no site")
    def how_to_use(self, obj):
        if not obj.pk:
            return "Salve para gerar a chave."
        return format_html(
            "<p>Só funciona chamado de um dos domínios acima (header <code>Origin</code>; o servidor do site manda o "
            "dele).</p><p><b>Planos:</b> <code>fetch(\"&lt;API&gt;/api/v1/public/plans/\", {{ headers: {{ "
            "\"X-Public-Key\": \"{}\" }} }})</code> — devolve <code>{{plans: [...]}}</code>.</p>"
            "<p><b>Formulários (leads e inscrições):</b> <code>POST &lt;API&gt;/api/v1/public/leads/</code> com o "
            "mesmo header e JSON <code>{{kind: \"lead\"|\"signup\", form, name, email, phone, company, document, plan, "
            "message, consent, page_url, utm_source, utm_medium, utm_campaign, extra: {{...}}}}</code>. Nome e e-mail "
            "ou telefone são obrigatórios. Chegam em \"Leads e inscrições do site\".</p>", obj.token)


class LeadStatusFilter(admin.SimpleListFilter):
    title = "situação"
    parameter_name = "status"

    def lookups(self, request, model_admin):
        return PublicLead.Status.choices

    def queryset(self, request, queryset):
        return queryset.filter(status=self.value()) if self.value() else queryset


@admin.register(PublicLead)
class PublicLeadAdmin(StarrpHistoryAdmin):
    """Leads e inscrições que os formulários do site mandaram (POST /api/v1/public/leads/). O que veio do site é
    só leitura; a equipe muda a situação e anota."""

    date_hierarchy = "created_at"
    actions = ("export_csv", "mark_contacted", "mark_converted", "mark_discarded")
    readonly_fields = ("site", "kind", "form", "name", "email", "phone", "company", "document", "plan", "message",
                       "extra", "consent", "origin", "page_url", "utm_source", "utm_medium", "utm_campaign", "ip",
                       "created_at")
    fieldsets = (
        ("Contato", {"fields": ("name", "email", "phone", "company", "document", "consent")}),
        ("Formulário", {"fields": ("kind", "form", "plan", "message", "extra")}),
        ("Acompanhamento", {"fields": ("status", "notes")}),
        ("De onde veio", {"fields": ("site", "origin", "page_url", "utm_source", "utm_medium", "utm_campaign", "ip",
                                     "created_at")}),
    )

    def __init__(self, model, admin_site):
        super().__init__(model, admin_site)
        self.list_display = ("name", "email", "phone", "kind", "form", "plan", "status", "origin", "created_at")
        self.list_filter = (LeadStatusFilter, "kind", "form", "plan", "site", "consent")
        self.search_fields = ("name", "email", "phone", "company", "document", "message")

    def has_add_permission(self, request):
        return False  # só o site cria

    def get_autocomplete_fields(self, request):
        return ()

    @admin.action(description="Exportar os selecionados (CSV)")
    def export_csv(self, request, queryset):
        import csv

        from django.http import HttpResponse

        def cell(value):  # veio da internet: planilha não pode rodar fórmula
            text = "" if value is None else str(value)
            return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text

        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="leads.csv"'
        response.write("﻿")  # Excel abre com acento
        writer = csv.writer(response, delimiter=";")
        columns = ("created_at", "kind", "form", "name", "email", "phone", "company", "document", "plan", "message",
                   "consent", "status", "origin", "page_url", "utm_source", "utm_medium", "utm_campaign", "notes")
        writer.writerow(columns)
        for lead in queryset.select_related("plan"):
            writer.writerow([cell(timezone.localtime(lead.created_at).strftime("%d/%m/%Y %H:%M")
                                  if name == "created_at" else getattr(lead, name)) for name in columns])
        return response

    def _mark(self, request, queryset, status):
        count = queryset.update(status=status, updated_at=timezone.now())
        self.message_user(request, f"{count} marcado(s) como \"{PublicLead.Status(status).label}\".")

    @admin.action(description="Marcar: em contato")
    def mark_contacted(self, request, queryset):
        self._mark(request, queryset, PublicLead.Status.CONTACTED)

    @admin.action(description="Marcar: virou cliente")
    def mark_converted(self, request, queryset):
        self._mark(request, queryset, PublicLead.Status.CONVERTED)

    @admin.action(description="Marcar: descartado")
    def mark_discarded(self, request, queryset):
        self._mark(request, queryset, PublicLead.Status.DISCARDED)


@admin.register(Account)
class AccountAdmin(StarrpHistoryAdmin):
    """Conta com o controle da plataforma: módulos, Cosmos (IA) e precificação (limite, consumo e chaves próprias)."""

    form = AccountAdminForm
    readonly_fields = ("plan_usage_now", "cosmos_key_now", "cosmos_usage_now", "price_usage_now", "price_sources_ready",
                       "seo_usage_now")
    prepopulated_fields = {"slug": ("name",)}
    # Conta nova: só o que identifica a empresa e o teste grátis. O resto nasce no padrão e se ajusta depois.
    add_fieldsets = (
        ("Empresa", {"fields": (("name", "slug"), ("document", "status"), ("email", "phone")),
                     "description": "O plano se escolhe em \"Assinatura\", logo abaixo. Cosmos, precificação, SEO e "
                                    "conta master ficam no padrão e aparecem para ajustar depois de salvar."}),
        ("Teste grátis", {"fields": ("trial_ends_at",),
                          "description": "Em branco = 7 dias a partir de hoje. Só vale enquanto a conta não tem plano."}),
    )
    fieldsets = (
        ("Empresa", {"fields": (("name", "slug"), ("document", "status"), ("email", "phone"), "logo",
                                ("timezone", "currency"))}),
        ("Plano e módulos", {"fields": ("plan_usage_now", "trial_ends_at", "extra_modules"),
                             "description": "O plano se troca em \"Assinatura\", no fim da página. Aqui só os "
                                            "módulos de cortesia, além dos do plano."}),
        ("Cosmos (IA)", {"classes": ("collapse",), "fields": (
            ("cosmos_enabled", "cosmos_voice_enabled"), "cosmos_usage_now",
            ("cosmos_daily_tokens", "cosmos_weekly_tokens", "cosmos_monthly_tokens"),
            ("cosmos_daily_digest", "cosmos_stock_advice"), ("cosmos_seo_ai", "cosmos_pricing_ai"),
            "cosmos_key_now", ("cosmos_api_key", "cosmos_api_key_clear"))}),
        ("Precificação", {"classes": ("collapse",), "fields": (
            ("price_tracking_enabled", "price_monthly_requests"), "price_usage_now",
            "price_sources", "price_sources_ready", "price_search_mode",
            ("price_tracking_hours", "price_min_margin"), ("price_band", "price_min_competitors"), "price_match_min",
            "price_scope")}),
        ("Analítico de SEO", {"classes": ("collapse",), "fields": ("seo_monthly_requests", "seo_usage_now", "seo_scope")}),
        ("Conta master (a dona do sistema)", {"classes": ("collapse",), "fields": (
            ("is_master", "master_store"), "master_actions", "master_lead_emails"),
            "description": "Só uma conta é a master. A mensalidade dos assinantes precisa da filial; o lead por "
                           "e-mail, não."}),
    )

    def get_fieldsets(self, request, obj=None):
        return self.add_fieldsets if obj is None else self.fieldsets

    def get_inlines(self, request, obj):
        if obj is None:
            return [SubscriptionInline]
        secret = [PriceTokenInline, SeoCredentialInline] if request.user.is_superuser else []
        return [SubscriptionInline, CosmosUsageInline, PriceUsageInline, SeoUsageInline, *secret]

    @admin.display(description="Plano e limites")
    def plan_usage_now(self, obj):
        if obj.pk is None:
            return "—"
        plan = plan_service.plan_of(obj)
        if plan is None:
            return "Sem plano (sem limites). Escolha o plano em \"Assinatura\", no fim da página."
        rows = " · ".join(f"{r['label']}: {r['used']} de {r['limit'] or '∞'}" for r in plan_service.usage(obj))
        modules = ", ".join(sorted(obj.active_modules() - {"base"})) or "só o básico"
        return f"{plan.name} — {rows} — módulos: {modules}"

    @admin.display(description="Chave da OpenAI em uso")
    def cosmos_key_now(self, obj):
        if obj.pk is None:
            return "—"
        key = obj.cosmos_api_key or ""
        return f"Própria da conta (…{key[-4:]})" if key else "A da plataforma (OPENAI_API_KEY)"

    def __init__(self, model, admin_site):
        super().__init__(model, admin_site)
        self.list_display = [*self.list_display, "cosmos_enabled", "cosmos_usage_now"]
        self.list_filter = [*self.list_filter, "cosmos_enabled"]

    @admin.display(description="Consumo da Cosmos agora")
    def cosmos_usage_now(self, obj):
        if obj.pk is None:
            return "—"
        rows = usage.limits(obj)
        if not rows:
            return f"Sem limite · {_tokens(usage.spent(obj, 'month'))} tokens neste mês"
        names = {"day": "hoje", "week": "na semana", "month": "no mês"}
        return " · ".join(f"{names[period]}: {_tokens(used)} de {_tokens(limit)} ({used * 100 // limit}%)"
                          for period, limit, used in rows)

    @admin.display(description="Consultas de busca neste mês")
    def seo_usage_now(self, obj):
        if obj.pk is None:
            return "—"
        used, limit = seo_keywords.used_this_month(obj), obj.seo_monthly_requests
        ready = "credencial pronta" if seo_keywords.configured(obj) else "sem credencial: só regras"
        return f"{_tokens(used)} de {_tokens(limit)} · {ready}" if limit else f"{_tokens(used)} (sem limite) · {ready}"

    @admin.display(description="Fontes prontas para usar")
    def price_sources_ready(self, obj):
        if obj.pk is None:
            return "—"
        return " · ".join(f"{row['label']}: {'pronta' if row['ready'] else 'falta chave'}" for row in price_sources.status(obj))

    @admin.display(description="Consultas de preço neste mês")
    def price_usage_now(self, obj):
        if obj.pk is None:
            return "—"
        used, limit = price_sources.used_this_month(obj), obj.price_monthly_requests
        return f"{_tokens(used)} de {_tokens(limit)} ({used * 100 // limit}%)" if limit else f"{_tokens(used)} (sem limite)"


for model in apps.get_app_config("starrp").get_models():
    # A chave própria só aparece dentro da conta, mascarada; a tela genérica mostraria o valor.
    if model.__name__.startswith("Historical") or model in (PriceSourceToken, SeoCredential):
        continue
    if not admin.site.is_registered(model):
        admin.site.register(model, StarrpHistoryAdmin if hasattr(model, "history") else StarrpAdmin)

def _superuser_only(request):
    """O admin é do SUPORTE (superusuário): ele mostra segredos (CSC, senha do A1, tokens) para poder corrigi-los.
    Staff comum não entra (rodada 1, P-13) — a conta administra tudo pela própria tela do Starrp. Exige as duas
    marcas: superusuário E equipe (`is_staff`)."""
    return bool(request.user.is_active and request.user.is_staff and request.user.is_superuser)


class SuperuserLoginForm(AdminAuthenticationForm):
    """Entra quem é superusuário E equipe (`is_staff`), como em `_superuser_only`. Com a senha certa e faltando uma
    das marcas, diz qual falta: o formulário padrão respondia "usuário ou senha incorretos" (sem `is_staff`) ou
    voltava calado ao login (sem superusuário)."""

    def confirm_login_allowed(self, user):
        AuthenticationForm.confirm_login_allowed(self, user)  # "conta inativa"; as marcas são conferidas abaixo
        if not user.is_superuser:
            raise forms.ValidationError(
                "Este usuário não tem acesso ao painel técnico: só superusuário entra aqui. Os administradores das "
                "contas usam o próprio Starrp.", code="not_superuser")
        if not user.is_staff:
            raise forms.ValidationError(
                "Superusuário sem a marca de equipe (is_staff): ligue-a para entrar no painel técnico.", code="not_staff")


admin.site.has_permission = _superuser_only
admin.site.login_form = SuperuserLoginForm
admin.site.site_header = "Starrp — Administração"
admin.site.site_title = "Starrp Admin"
admin.site.index_title = "Visão geral"
