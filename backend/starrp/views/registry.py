"""Cadastros e configurações: views declarativas (CRUD + filtros)."""
from django.db.models import Count, F, Q, Sum
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import SAFE_METHODS

from starrp.core.affiliate_portal import AffiliatePortalMixin
from starrp.core.bulk import bulk_action
from starrp.core.bulk_helpers import add_tags, related_param
from starrp.core.errors import BusinessError, StateConflict
from starrp.core.parsers import ObjectJSONParser
from starrp.core.viewsets import ReadOnlyTenantViewSet, TenantViewSet
from starrp.models import (
    Customer, CustomerAddress, CustomerGroup, Permission, Role, Store, Supplier, Tag, Terminal, UserProfile,
)
from starrp.serializers import company, operations, partners, users
from starrp.core.permissions import has_permission_code, is_account_admin
from starrp.services import checkout, customer_credits, finance, fiscal_data, fiscal_emission, loyalty, wallet
from starrp.services.store_access import sellers_of, visible_profiles
from starrp.views.fiscal import check_fiscal_config


class CustomerGroupViewSet(TenantViewSet):
    model = CustomerGroup
    serializer_class = partners.CustomerGroupSerializer
    permission_code = "partners"
    filterset_fields = ["is_active"]
    search_fields = ["name", "description"]


class CustomerViewSet(AffiliatePortalMixin, TenantViewSet):
    """O login do afiliado usa esta mesma rota: vê a base toda e edita só os clientes que ele cadastrou
    (core/affiliate_portal, `portal_read_all`)."""
    portal_read_all = True
    portal_actions = ("add_address",)
    portal_any_record = ("add_address",)
    model = Customer
    serializer_class = partners.CustomerSerializer
    permission_code = "partners"
    select_related = ("affiliate",)
    prefetch_related = ("addresses", "groups", "tags")
    # `affiliate__isnull=false`: a lista "Clientes indicados" do menu Afiliação.
    filterset_fields = {"person_type": ["exact"], "is_active": ["exact"], "groups": ["exact"],
                        "affiliate": ["exact", "isnull"]}
    search_fields = ["name", "legal_name", "document", "phone", "email"]
    ordering_annotations = {"credit_balance": Sum("credits__amount", filter=Q(credits__deleted_at__isnull=True))}
    # Trocar os pontos do cliente por crédito é de quem atende no balcão.
    action_permissions = {"grant_credit": "partners.credit", "wallet": "partners.view", "redeem_points": "sales.manage",
                          "add_address": "partners.update"}

    def get_queryset(self):
        from starrp.views.catalog import filter_by_tag

        return filter_by_tag(super().get_queryset(), self.request)

    def paginate_queryset(self, queryset):
        # O saldo com validade sai da mesma conta do caixa (`services/wallet.py`), uma consulta para a página toda:
        # a soma simples das linhas mostraria na lista um crédito vencido que o PDV recusa.
        page = super().paginate_queryset(queryset)
        if page:
            totals = wallet.credit_balances([c.pk for c in page])
            for customer in page:
                customer.credit_total = totals[customer.pk]
        return page

    def perform_destroy(self, instance):
        if finance.open_receivables(instance) > 0:
            raise StateConflict("Este cliente tem parcelas em aberto: receba ou cancele antes de excluir.")
        if checkout.credit_balance(instance) > 0 or finance.party_credit(customer=instance) > 0:
            raise StateConflict("Este cliente tem crédito ou vale-troca: acerte antes de excluir.")
        super().perform_destroy(instance)

    @extend_schema(request=partners.CustomerAddressSerializer, responses={201: partners.CustomerAddressSerializer})
    @action(detail=True, methods=["post"], url_path="add-address")
    def add_address(self, request, pk=None):
        """Acrescenta UM endereço, sem mexer nos que existem. É o que o afiliado pode fazer num cliente que não cadastrou
        (ele vê a base toda, mas só edita os dele): lançar a entrega de um pedido num endereço novo."""
        customer = self.get_object()
        body = partners.CustomerAddressSerializer(data=request.data, context=self.get_serializer_context())
        body.is_valid(raise_exception=True)
        row = {k: v for k, v in body.validated_data.items() if k not in ("id", "customer", "is_billing")}
        first = not customer.addresses.filter(deleted_at__isnull=True).exists()
        if row.get("is_default") or first:
            customer.addresses.filter(deleted_at__isnull=True).update(is_default=False)
        count = customer.addresses.filter(deleted_at__isnull=True).count()
        address = CustomerAddress.all_objects.create(
            **{**row, "is_default": bool(row.get("is_default") or first),
               "label": (row.get("label") or "").strip() or ("Principal" if first else f"Endereço {count + 1}")},
            account_id=customer.account_id, customer=customer, created_by=request.user, updated_by=request.user)
        return Response(partners.CustomerAddressSerializer(address, context=self.get_serializer_context()).data, status=201)

    @extend_schema(request=partners.CustomerCreditGrantInput, responses={201: operations.CustomerCreditSerializer})
    @action(detail=True, methods=["post"], url_path="grant-credit")
    def grant_credit(self, request, pk=None):
        profile = getattr(request.user, "profile", None)
        is_director = bool(profile and any(role.code == "director" for role in profile.roles_all()))
        if not is_account_admin(request.user) and not is_director:
            raise PermissionDenied("Somente administradores da conta e diretores podem conceder crédito.")
        body = partners.CustomerCreditGrantInput(data=request.data, context=self.get_serializer_context())
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        # Sem o campo: a validade padrão da conta. Com ele vazio: a pessoa escolheu que não vence.
        data.setdefault("expires_at", loyalty.default_credit_expiry(request.account.pk))
        credit = customer_credits.grant(self.get_object(), request.user, **data)
        return Response(operations.CustomerCreditSerializer(credit).data, status=201)

    @action(detail=True, methods=["get"])
    def wallet(self, request, pk=None):
        """Saldo de crédito e de pontos, o que vence primeiro e quanto os pontos valem."""
        rules = loyalty.existing(request.account.pk)
        return Response({**loyalty.summary(self.get_object()), "credit_days": rules.credit_days if rules else 0})

    @action(detail=True, methods=["post"], url_path="redeem-points")
    def redeem_points(self, request, pk=None):
        """Troca pontos por crédito na carteira: {"points"?} (vazio = tudo que dá)."""
        body = partners.RedeemPointsInput(data=request.data)
        body.is_valid(raise_exception=True)
        customer = self.get_object()
        loyalty.redeem(customer, request.user, body.validated_data.get("points"))
        return Response(loyalty.summary(customer), status=201)

    @bulk_action("Adicionar a um grupo", icon="pi pi-bookmark", params=[
        {"name": "group", "label": "Grupo", "type": "relation", "required": True, "creatable": True,
         "relation": {"endpoint": "/customers/groups/"}}])
    def bulk_add_group(self, request, queryset, params):
        group = related_param(request, params, "group", CustomerGroup, "o grupo")
        for customer in queryset:
            self.check_writable(customer)
            customer.groups.add(group)
        return {"affected": queryset.count()}

    @bulk_action("Adicionar tags", icon="pi pi-hashtag", params=[
        {"name": "tags", "label": "Tags", "type": "tags", "required": True,
         "tagSource": {"endpoint": "/tags/", "params": {"scope": "customer"}}}])
    def bulk_add_tags(self, request, queryset, params):
        return add_tags(self, request, queryset, params, Tag.Scope.CUSTOMER)



class CustomerAddressViewSet(TenantViewSet):
    model = CustomerAddress
    serializer_class = partners.CustomerAddressSerializer
    permission_code = "partners"
    filterset_fields = ["customer"]


class SupplierViewSet(TenantViewSet):
    model = Supplier
    serializer_class = partners.SupplierSerializer
    permission_code = "partners"
    filterset_fields = ["is_active"]
    search_fields = ["name", "legal_name", "document"]


class StoreViewSet(TenantViewSet):
    model = Store
    serializer_class = company.StoreSerializer
    permission_code = "settings"
    # O seletor de loja precisa listar mesmo para quem não gerencia lojas.
    action_permissions = {"list": None, "retrieve": None, "fiscal": None, "fiscal_certificate": None}
    filterset_fields = ["is_active", "state", "kind", "parent"]
    search_fields = ["name", "legal_name", "cnpj", "city"]
    select_related = ("parent",)
    # Hierarquia: a lista abre a matriz e mostra quem responde a ela (`?root=1` / `?parent=`).
    tree_parent = "parent"

    def _scope_store(self, qs):
        # A filial ativa do seletor recorta os DADOS, não o cadastro de filiais: com uma escolhida, a tela
        # "Filiais" e os campos que escolhem filial continuam listando todas as permitidas (o manager já
        # tira as que a pessoa não acessa).
        return qs

    def perform_create(self, serializer):
        from starrp.services.provisioning import create_store

        if self._restricted():
            raise PermissionDenied("Só quem acessa todas as filiais pode criar uma filial nova.")

        data = dict(serializer.validated_data)
        raw = data.pop("cash_action_password", None)
        store = create_store(self.request.account, data.pop("name"), **data)
        if raw:
            store.set_cash_action_password(raw)
            store.save(update_fields=["cash_action_password"])
        serializer.instance = store

    def perform_update(self, serializer):
        # R4-05: apontar a filial para os dados fiscais de outra entregava o certificado e o CSC dela.
        if "fiscal_config" in serializer.validated_data:
            new, old = serializer.validated_data["fiscal_config"], serializer.instance.fiscal_config
            for config in (new, old):
                if new != old and config is not None:
                    check_fiscal_config(self.request, config)
        super().perform_update(serializer)

    def initial(self, request, *args, **kwargs):
        # O certificado da aba "Nota fiscal" chega em multipart: a base exige corpo JSON-objeto.
        if self.action == "fiscal_certificate":
            return super(TenantViewSet, self).initial(request, *args, **kwargs)
        return super().initial(request, *args, **kwargs)

    def _fiscal_permission(self, request, write):
        if not has_permission_code(request.user, "fiscal.manage" if write else "fiscal.view"):
            raise PermissionDenied("A nota fiscal da filial é de quem administra o fiscal.")

    @action(detail=True, methods=["get", "post"])
    def fiscal(self, request, pk=None):
        """Aba "Nota fiscal" da filial. GET: a conferência da emissão (o que falta, o que cada PDV recebe).
        POST: grava ambiente, regime, emissão no PDV, contingência e CSC nos dados fiscais (cria pelo CNPJ)."""
        write = request.method == "POST"
        self._fiscal_permission(request, write)
        store = self.get_object()
        if write:
            check_store_fiscal(request, store)
            fiscal_emission.apply_store_settings(store, request.data, request.user)
            store.refresh_from_db()
        return Response(fiscal_emission.readiness(store))

    @action(detail=True, methods=["post"], url_path="fiscal/certificate",
            parser_classes=[MultiPartParser, FormParser, ObjectJSONParser])
    def fiscal_certificate(self, request, pk=None):
        """Certificado A1 (.pfx + senha) nos dados fiscais da filial (cria pelo CNPJ se faltar)."""
        from starrp.views.fiscal import MAX_PFX_BYTES

        self._fiscal_permission(request, True)
        store = self.get_object()
        check_store_fiscal(request, store)
        upload, password = request.data.get("file"), str(request.data.get("password", ""))
        if upload is None or not hasattr(upload, "read"):
            raise BusinessError("Envie o arquivo do certificado (.pfx).")
        if upload.size > MAX_PFX_BYTES:
            raise BusinessError("Arquivo grande demais para um certificado A1.")
        config = store.fiscal_config if store.fiscal_config and store.fiscal_config.deleted_at is None else None
        fiscal_data.save_certificate(config or fiscal_data.from_store(store, request.user), upload, password)
        store.refresh_from_db()
        return Response(fiscal_emission.readiness(store))


def check_store_fiscal(request, store):
    """Dados fiscais compartilhados com filial que a pessoa não acessa só mudam por quem acessa todas (R4-05):
    os já ligados à filial e os do mesmo CNPJ, que seriam ligados agora."""
    config = store.fiscal_config if store.fiscal_config and store.fiscal_config.deleted_at is None else None
    config = config or fiscal_data.existing_for(store)
    if config is not None:
        check_fiscal_config(request, config)


class TerminalViewSet(TenantViewSet):
    model = Terminal
    serializer_class = company.TerminalSerializer
    permission_code = "settings"
    filterset_fields = ["device_type", "is_active"]

    @action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        terminal = self.get_object()
        terminal.is_active, terminal.revoked_at = False, timezone.now()
        terminal.revoked_reason = request.data.get("reason", "")
        terminal.save()
        return Response(self.get_serializer(terminal).data)


class PermissionViewSet(ReadOnlyTenantViewSet):
    serializer_class = users.PermissionSerializer
    queryset = Permission.objects.all()
    permission_code = "users"

    def get_queryset(self):
        return Permission.objects.all()


class RoleViewSet(TenantViewSet):
    """Perfis de acesso: os do sistema (o administrador ajusta desconto, ativo e a matriz) e os que o
    administrador da conta cria. Só o administrador da conta grava (ver `check_permissions`)."""

    model = Role
    serializer_class = users.RoleSerializer
    permission_code = "users"
    prefetch_related = ("permissions",)
    filterset_fields = ["is_active", "is_system", "area"]
    search_fields = ["name", "area"]
    ordering_fields = ["rank", "name", "area"]

    def get_queryset(self):
        # `user_count` do serializer numa query só (antes: 2 contagens por cargo).
        return super().get_queryset().annotate(
            main_users=Count("profiles", filter=Q(profiles__deleted_at__isnull=True), distinct=True),
            extra_users=Count("extra_profiles", distinct=True, filter=Q(extra_profiles__deleted_at__isnull=True)
                              & ~Q(extra_profiles__role=F("pk"))),
        )

    def check_permissions(self, request):
        """Cargo define o acesso de todos que estão nele: só o administrador da conta muda (rodada 1, P-2). Sem
        isso, quem tem `users.manage` subia o desconto máximo do próprio cargo ou desligava o do Diretor."""
        super().check_permissions(request)
        if request.method not in SAFE_METHODS and not is_account_admin(request.user):
            raise PermissionDenied("Só o administrador da conta altera perfis de acesso.")

    def perform_destroy(self, instance):
        if instance.is_system and not self.request.user.is_superuser:
            raise StateConflict("Perfil de acesso do sistema: desative em vez de excluir.")
        if (instance.profiles.filter(deleted_at__isnull=True).exists()
                or instance.extra_profiles.filter(deleted_at__isnull=True).exists()):
            raise StateConflict("Há usuários neste perfil de acesso: troque o perfil deles antes de excluir.")
        super().perform_destroy(instance)


class UserProfileViewSet(TenantViewSet):
    model = UserProfile
    serializer_class = users.UserProfileSerializer
    permission_code = "users"
    select_related = ("user", "role", "default_store")
    prefetch_related = ("stores", "extra_roles", "extra_permissions")
    filterset_fields = ["role", "stores", "all_stores", "is_active", "is_seller"]

    def get_queryset(self):
        return visible_profiles(super().get_queryset())
    search_fields = ["user__username", "user__first_name", "user__last_name", "seller_code"]

    action_permissions = {"sellers": None}

    @action(detail=False, methods=["get"])
    def sellers(self, request):
        """Lista curta de vendedores ativos para o seletor do PDV."""
        if request.store is None:
            raise StateConflict("Selecione a filial (X-Store-ID) para listar os vendedores dela.")
        rows = sellers_of(request.store)
        return Response([
            {"user_id": p.user_id, "name": p.user.get_full_name() or p.user.username, "code": p.seller_code}
            for p in rows
        ])

    def check_writable(self, instance):
        """Ações em massa (ativar/desativar) passam por aqui, não pelo serializer: a mesma regra de nível
        (S-24) e ninguém desliga o próprio acesso."""
        super().check_writable(instance)
        # Em massa só se liga/desliga acesso: o próprio não. (No PATCH comum o serializer confere campo a campo.)
        if getattr(self, "action", None) == "bulk" and instance.user_id == self.request.user.pk:
            raise PermissionDenied("Você não pode alterar o seu próprio acesso.")
        problem = users.target_problem(self.request.user, instance)
        if problem:
            raise PermissionDenied(problem)

    def perform_destroy(self, instance):
        if instance.user_id == self.request.user.pk:
            raise StateConflict("Você não pode excluir o próprio usuário.")
        problem = users.target_problem(self.request.user, instance)  # S-24
        if problem:
            raise PermissionDenied(problem)
        instance.user.is_active = False
        instance.user.save(update_fields=["is_active"])
        super().perform_destroy(instance)

