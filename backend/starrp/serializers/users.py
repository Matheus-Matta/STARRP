from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils.crypto import get_random_string
from django.utils.text import slugify
from rest_framework import serializers

from starrp.core.permissions import is_account_admin, role_rank, user_permission_codes
from starrp.core.serializers import TenantSerializer
from starrp.models import Permission, Role, Store, UserProfile

User = get_user_model()


class PermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Permission
        fields = "__all__"


class RoleSerializer(TenantSerializer):
    """Perfil de acesso. Os do SISTEMA (`is_system`, do catálogo): a conta ajusta desconto, ativo e permissões;
    nome e nível vêm do catálogo. Os da CONTA (criados pelo administrador dela): tudo editável, mas nunca viram
    administrador da conta e o nível fica abaixo do Administrador (`MAX_CUSTOM_RANK`)."""

    LOCKED = ("code", "name", "area", "description", "rank", "is_account_admin")
    MAX_CUSTOM_RANK = 95  # o mesmo do Diretor; o Administrador (100) fica acima de qualquer perfil criado pela conta
    code = serializers.SlugField(max_length=60, required=False, help_text="Gerado do nome nos perfis da conta.")
    permissions = serializers.SlugRelatedField(slug_field="code", many=True, queryset=Permission.objects.all())
    user_count = serializers.SerializerMethodField()
    permission_names = serializers.SerializerMethodField(help_text='Para ler: "Logística: gerenciar", "Estoque: ver".')

    class Meta:
        model = Role
        fields = "__all__"
        read_only_fields = ["is_system"]

    def get_permission_names(self, obj):
        return [p.name for p in sorted(obj.permissions.all(), key=lambda p: (p.sort_order, p.code))]

    def get_user_count(self, obj):
        if hasattr(obj, "main_users"):  # anotado pela RoleViewSet
            return obj.main_users + obj.extra_users
        return obj.profiles.filter(deleted_at__isnull=True).count() + obj.extra_profiles.filter(
            deleted_at__isnull=True).exclude(role=obj).count()

    def validate_permissions(self, value):
        """`manage` é interno e representa Criar + Editar + Excluir juntos."""
        selected = {permission.code: permission for permission in value}
        areas = {code.rsplit(".", 1)[0] for code in selected}
        for area in areas:
            writes = {f"{area}.{operation}" for operation in ("create", "update", "delete")}
            manage_code = f"{area}.manage"
            if writes <= selected.keys():
                manage = Permission.objects.filter(code=manage_code).first()
                if manage is not None:
                    selected[manage.code] = manage
            else:
                selected.pop(manage_code, None)
        # Nos recursos especiais, acesso total sempre carrega também o acesso normal.
        for area in ("cosmos", "pricing", "seo"):
            full_code, access_code = f"{area}.full", f"{area}.access"
            if full_code in selected and access_code not in selected:
                access = Permission.objects.filter(code=access_code).first()
                if access is not None:
                    selected[access.code] = access
        return list(selected.values())

    def validate(self, attrs):
        attrs = super().validate(attrs)
        request = self.context.get("request")
        if request is None or request.user.is_superuser:
            return attrs
        if self.instance is not None and self.instance.is_system:
            changed = [f for f in self.LOCKED if f in attrs and self._differs(f, attrs[f])]
            if changed:
                raise serializers.ValidationError(
                    {changed[0]: "Perfil de acesso do sistema: nome, área e nível vêm do sistema; ajuste as permissões na matriz."})
            return attrs
        # Perfil da conta: o código é do sistema (não muda) e o perfil nunca vira administrador da conta.
        attrs.pop("code", None)
        if attrs.get("is_account_admin"):
            raise serializers.ValidationError({"is_account_admin": "Só o perfil Administrador é administrador da conta."})
        attrs["is_account_admin"] = False
        rank = attrs.get("rank", self.instance.rank if self.instance is not None else 10)
        if not 1 <= rank <= self.MAX_CUSTOM_RANK:
            raise serializers.ValidationError({"rank": f"Informe um nível de 1 a {self.MAX_CUSTOM_RANK}."})
        return attrs

    def validate_name(self, value):
        value = value.strip()
        account = getattr(self.context.get("request"), "account", None)
        same = Role.all_objects.filter(account=account, name__iexact=value, deleted_at__isnull=True)
        if self.instance is not None:
            same = same.exclude(pk=self.instance.pk)
        if account is not None and same.exists():
            raise serializers.ValidationError("Já existe um perfil de acesso com este nome.")
        return value

    def create(self, validated_data):
        if not validated_data.get("code"):
            # Prefixo próprio: um perfil novo do catálogo nunca tem o mesmo código (e não "adota" o da conta).
            validated_data["code"] = f"conta-{slugify(validated_data['name'])[:40] or 'perfil'}-{get_random_string(6).lower()}"
        return super().create(validated_data)

    def _differs(self, field, value):
        if self.instance is None:
            return True
        if field == "permissions":
            return {p.code for p in value} != set(self.instance.permissions.values_list("code", flat=True))
        return getattr(self.instance, field) != value


def _restrictions(codes):
    """As restrições ("<área>.own_only": ver só os vinculados a ele) entre os códigos."""
    return {code for code in codes if code.endswith(".own_only")}


def _widening(codes):
    """Os códigos que AMPLIAM acesso (tudo menos as restrições)."""
    return set(codes) - _restrictions(codes)


def target_problem(actor, profile):
    """Por que `actor` não pode mexer no usuário `profile` (S-24); `None` = pode.

    Só no seu nível ou abaixo: sem isso o Suporte de TI troca a senha, desativa ou exclui o administrador da
    conta. O admin da conta mexe em todos; ninguém (além do suporte) mexe no superusuário. Vale para editar,
    excluir e as ações em massa (ativar/desativar)."""
    if actor is None or actor.is_superuser or profile is None:
        return None
    if profile.user.is_superuser:
        return "Este usuário é do suporte e não se edita pela conta."
    if profile.user_id == actor.pk or is_account_admin(actor):
        return None
    # Estritamente abaixo (dois gerentes não trocam a senha um do outro) e SEM acesso que eu não tenho: um
    # cargo menor pode ter permissão que o meu não tem (auxiliar financeiro x TI) — trocar a senha dele
    # seria herdar esse acesso (rodada 1, P-1).
    if profile.is_account_admin or profile.rank >= role_rank(actor):
        return "Você não pode alterar um usuário do seu nível ou acima."
    mine = user_permission_codes(actor)
    theirs = profile.permission_codes()
    if "*" not in mine and not _widening(theirs) <= mine:
        return "Este usuário tem acesso que você não tem: só um superior altera."
    # "Só os vinculados" é restrição: quem a tem não mexe em quem não tem (veria mais que ele).
    if "*" not in mine and _restrictions(mine) - _restrictions(theirs):
        return "Este usuário vê registros que você não vê: só um superior altera."
    allowed, theirs = getattr(actor, "profile", None), profile.allowed_store_ids()
    mine_stores = allowed.allowed_store_ids() if allowed is not None else None
    if mine_stores is not None and (theirs is None or not set(theirs) <= set(mine_stores)):
        return "Este usuário acessa filial que você não acessa."
    return None


class UserProfileSerializer(TenantSerializer):
    """Usuário da conta: cria/edita o login (auth.User) e o perfil juntos."""

    username = serializers.CharField(source="user.username")
    first_name = serializers.CharField(source="user.first_name", required=False, allow_blank=True)
    last_name = serializers.CharField(source="user.last_name", required=False, allow_blank=True)
    email = serializers.EmailField(source="user.email", required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, required=False, min_length=6)
    role_name = serializers.CharField(source="role.name", read_only=True)
    roles_label = serializers.SerializerMethodField(help_text="Perfil de acesso principal + somados, para a lista.")
    user_id = serializers.IntegerField(source="user.pk", read_only=True, help_text="Id do login (operadores do caixa).")
    full_name = serializers.SerializerMethodField()
    extra_permissions = serializers.SlugRelatedField(
        slug_field="code", many=True, queryset=Permission.objects.all(), required=False
    )

    class Meta:
        model = UserProfile
        exclude = ["user"]

    def get_full_name(self, obj):
        return obj.user.get_full_name() or obj.user.username

    def get_roles_label(self, obj):
        return " + ".join(r.name for r in obj.roles_all())

    #: O que define o ACESSO do usuário: ninguém mexe nisso no próprio perfil (S-03).
    ACCESS_FIELDS = ("role", "extra_roles", "extra_permissions", "stores", "all_stores", "default_store",
                     "is_active", "cosmos_enabled", "is_seller", "commission_percent")

    def validate_password(self, value):
        user = self.instance.user if self.instance is not None else None
        try:
            validate_password(value, user=user)
        except DjangoValidationError as error:
            raise serializers.ValidationError(list(error.messages)) from error
        return value

    def _check_grants(self, request, attrs, every):
        """Só concede o que tem (S-03): permissões avulsas e as dos cargos NOVOS precisam estar entre as de
        quem grava. O que o usuário já tinha fica (editar outro campo não exige ter tudo dele)."""
        if request is None or is_account_admin(request.user):
            return
        mine = user_permission_codes(request.user)
        current_perms, current_roles = set(), set()
        if self.instance is not None:
            current_perms = set(self.instance.extra_permissions.values_list("code", flat=True))
            current_roles = {self.instance.role_id, *self.instance.extra_roles.values_list("pk", flat=True)}
        if "extra_permissions" in attrs:
            wanted = {p.code for p in attrs["extra_permissions"]}
            beyond = sorted(_widening(wanted - current_perms) - mine)  # pôr restrição ("só os vinculados") sempre pode
            if beyond:
                raise serializers.ValidationError(
                    {"extra_permissions": f"Você não pode conceder permissão que não tem ({', '.join(beyond)})."})
            lifted = sorted(_restrictions(current_perms - wanted) & mine)
            if lifted:
                raise serializers.ValidationError(
                    {"extra_permissions": f"Você não pode tirar uma restrição que você mesmo tem ({', '.join(lifted)})."})
        for role in every:
            if role.pk in current_roles:
                continue
            beyond = sorted(_widening(set(role.permissions.values_list("code", flat=True))) - mine)
            if beyond:
                field = "role" if role == attrs.get("role") else "extra_roles"
                raise serializers.ValidationError(
                    {field: f"O perfil de acesso {role.name} dá acesso que você não tem ({', '.join(beyond[:5])})."})

    def _check_self(self, request, attrs):
        """Ninguém altera o próprio acesso (perfil de acesso, permissões, filiais, ativo, Cosmos): só nome, e-mail e senha."""
        if request is None or self.instance is None or request.user.is_superuser:
            return
        if self.instance.user_id != request.user.pk:
            return
        for field in self.ACCESS_FIELDS:
            if field not in attrs:
                continue
            value, current = attrs[field], getattr(self.instance, field, None)
            if hasattr(current, "all"):  # many-to-many
                changed = {getattr(v, "pk", v) for v in value} != set(current.values_list("pk", flat=True))
            else:
                changed = value != current
            if changed:
                raise serializers.ValidationError({field: "Você não pode alterar o seu próprio acesso. Peça a um superior."})

    def _check_target(self, request):
        """Só edita quem está no seu nível ou abaixo (S-24, `target_problem`)."""
        if request is None or self.instance is None:
            return
        problem = target_problem(request.user, self.instance)
        if problem:
            raise serializers.ValidationError(problem)

    def validate(self, attrs):
        """Sem escalada de acesso: quem é de filial só concede o que ele tem."""
        attrs = super().validate(attrs)
        request = self.context.get("request")
        self._check_target(request)
        self._check_self(request, attrs)
        allowed = getattr(request, "allowed_store_ids", None)
        stores = attrs.get("stores", getattr(self.instance, "stores", None) and list(self.instance.stores.all()))
        all_stores = attrs.get("all_stores", getattr(self.instance, "all_stores", False))
        role = attrs.get("role") or getattr(self.instance, "role", None)
        extra = attrs.get("extra_roles")
        if extra is None:
            extra = list(self.instance.extra_roles.all()) if self.instance is not None else []
        extra = [r for r in extra if role is None or r.pk != role.pk]  # o principal não se repete
        if "extra_roles" in attrs:
            attrs["extra_roles"] = extra
        every = [r for r in [role, *extra] if r is not None]
        self._check_affiliate_role(every)
        admin = any(r.is_account_admin for r in every)
        if allowed is not None:
            if all_stores:
                raise serializers.ValidationError({"all_stores": "Só quem acessa todas as filiais concede este acesso."})
            if admin:
                raise serializers.ValidationError({"role": "Só quem acessa todas as filiais atribui o perfil de administrador."})
        if request is not None:
            above = [r for r in every if r.rank > role_rank(request.user)]
            if above:
                field = "role" if above[0] == role else "extra_roles"
                raise serializers.ValidationError({field: f"Você não pode atribuir um perfil de acesso acima do seu ({above[0].name})."})
        self._check_grants(request, attrs, every)
        if not all_stores and not admin and not stores:
            raise serializers.ValidationError({"stores": "Informe ao menos uma filial (ou marque todas as filiais)."})
        default = attrs.get("default_store")
        if default is not None and not all_stores and stores and default not in stores:
            raise serializers.ValidationError({"default_store": "A filial padrão precisa estar entre as filiais do usuário."})
        return attrs

    def _check_affiliate_role(self, every):
        """O perfil Afiliado é do login criado no cadastro do afiliado (Vendas → Afiliados): nem se dá a alguém da equipe,
        nem o login do afiliado ganha outro perfil por aqui (ele chegaria às vendas e aos clientes da loja)."""
        from starrp.services.access_catalog import AFFILIATE_ROLE

        was = self.instance is not None and self.instance.role.code == AFFILIATE_ROLE
        has = any(r.code == AFFILIATE_ROLE for r in every)
        if was and (len(every) != 1 or not has):
            raise serializers.ValidationError({"role": "Login de afiliado: o acesso se ajusta no cadastro do afiliado."})
        if has and not was:
            raise serializers.ValidationError({"role": "O perfil Afiliado é criado no cadastro do afiliado (Vendas → Afiliados)."})

    def validate_username(self, value):
        qs = User.objects.filter(username=value)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.user_id)
        if qs.exists():
            raise serializers.ValidationError("Nome de usuário já em uso.")
        return value

    @transaction.atomic
    def create(self, validated_data):
        user_data = validated_data.pop("user")
        password = validated_data.pop("password", None)
        if not password:
            raise serializers.ValidationError({"password": "Informe a senha inicial."})
        user = User.objects.create_user(password=password, **user_data)
        return super().create({**validated_data, "user": user})

    @transaction.atomic
    def update(self, instance, validated_data):
        user_data = validated_data.pop("user", {})
        password = validated_data.pop("password", None)
        # R4-18: o link enviado ao e-mail antigo (ou antes da senha nova, ou de quem foi desligado) morre aqui.
        email = user_data.get("email", instance.user.email)
        stale_links = bool(password) or email != instance.user.email or validated_data.get("is_active") is False
        for field, value in user_data.items():
            setattr(instance.user, field, value)
        if password:
            instance.user.set_password(password)
        instance.user.save()
        if stale_links:
            from starrp.services import password_reset

            password_reset.invalidate(instance.user)
        updated = super().update(instance, validated_data)
        if password:  # S-12: senha nova derruba as sessões abertas com a antiga (depois do save do perfil)
            from starrp.services import sessions

            sessions.revoke_all(instance.user)
            updated.refresh_from_db(fields=["sessions_revoked_at"])
        return updated


class MeSerializer(serializers.Serializer):
    def to_representation(self, request):
        user = request.user
        profile = getattr(request, "profile", None) or getattr(user, "profile", None)
        from starrp.core.permissions import can_use_cosmos, is_account_admin, user_permission_codes

        return {
            "id": user.pk,
            "username": user.username,
            "name": user.get_full_name() or user.username,
            "email": user.email,
            "is_superuser": user.is_superuser,
            "is_account_admin": is_account_admin(user),
            "can_use_cosmos": bool(request.account and request.account.cosmos_active and can_use_cosmos(user)),
            "account": {"id": str(request.account.id), "name": request.account.name,
                        # Endereço público da empresa: a página "Trabalhe conosco" (/trabalhe-conosco/<slug>).
                        "slug": request.account.slug,
                        "modules": request.account.session_modules(),
                        # Logo da empresa (impressões); sem ele, a tela usa o do Starrp.
                        "logo_url": request.account.logo.file.url if request.account.logo_id else None,
                        # Conta master: mostra a gestão de assinantes. Teste grátis: o aviso de quantos dias faltam.
                        "is_master": request.account.is_master,
                        "trial_ends_at": request.account.trial_until()}
            if request.account else None,
            "role": {"code": profile.role.code, "name": profile.role.name, "rank": profile.rank} if profile else None,
            "roles": [{"code": r.code, "name": r.name} for r in profile.roles_all()] if profile else [],
            "all_stores": getattr(request, "allowed_store_ids", None) is None,
            "stores": [{"id": str(store.pk), "name": store.name} for store in Store.objects.all()],
            "active_store_id": str(request.store.pk) if getattr(request, "store", None) else None,
            # Loja principal do usuário: o PDV entra nela quando a retaguarda está em "todas as lojas".
            "default_store_id": str(profile.default_store_id) if profile and profile.default_store_id else None,
            "is_seller": bool(profile and profile.is_seller),
            # Avisos do sino também por e-mail (a própria pessoa escolhe no menu do usuário).
            "email_alerts": profile.email_alerts if profile else "off",
            "permissions": sorted(user_permission_codes(user)),
            # Login de afiliado: a tela abre no painel dele (só o que é dele).
            "affiliate": self._affiliate(user),
        }

    @staticmethod
    def _affiliate(user):
        from starrp.services import affiliates

        if not affiliates.is_affiliate_user(user):
            return None
        found = affiliates.portal_affiliate(user)
        return {"id": str(found.pk), "name": found.name, "code": found.code} if found else {"id": None}
