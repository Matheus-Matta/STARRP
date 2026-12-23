"""O login do afiliado nas telas comuns (orçamentos e clientes): as mesmas rotas, outro acesso.

Para o login de perfil `affiliate` (services/affiliates.is_affiliate_user), a view:
- confere as permissões do painel (`affiliate_portal.*`) no lugar das da área (`sales`, `partners`) — o afiliado não
  tem nenhuma permissão de vendas, então não chega ao PDV, às vendas nem aos clientes da loja;
- só abre ver, criar, editar e as ações de `portal_actions` (o resto — excluir, ações em massa, crédito... — nega);
- lista e abre SÓ os registros dele (`affiliate`), e o que ele cria ou edita fica sempre dele (o campo vindo do
  cliente é ignorado). Com `portal_read_all` (clientes), lista e abre a base toda da conta, mas só edita o que ELE
  criou (`created_by`) — fora as ações de `portal_any_record` (acrescentar endereço a um cliente que não é dele).
Para qualquer outro login, nada muda.
"""
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

PORTAL_AREA = "affiliate_portal"
DENY = f"{PORTAL_AREA}.none"  # código que ninguém tem
OPEN_ACTIONS = {"list", "retrieve", "create", "update", "partial_update", "metadata"}
READ_ACTIONS = {"list", "retrieve", "metadata"}


class AffiliatePortalMixin:
    portal_actions = ()  # ações a mais que o afiliado roda (com `affiliate_portal.update`)
    portal_fields = {}  # valores fixos para o que ele grava (ex.: `seller`: None)
    portal_read_all = False  # vê a base toda; edita só o que ele criou
    portal_any_record = ()  # com `portal_read_all`: ações que valem em qualquer registro da base (ex.: novo endereço)

    def initial(self, request, *args, **kwargs):
        from starrp.services import affiliates

        self.portal = None
        if affiliates.is_affiliate_user(request.user):
            self.portal = affiliates.portal_affiliate(request.user) or False
            self.permission_code = PORTAL_AREA
            actions = {*type(self).action_permissions, *self.portal_actions}
            self.action_permissions = {a: (f"{PORTAL_AREA}.update" if a in self.portal_actions else DENY)
                                       for a in actions}
            if self.action not in OPEN_ACTIONS and self.action not in self.portal_actions:
                raise PermissionDenied("Você não tem permissão para esta ação.")
            if self.portal is False:
                raise PermissionDenied("Seu cadastro de afiliado está inativo.")
        super().initial(request, *args, **kwargs)

    def get_queryset(self):
        qs = super().get_queryset()
        portal = getattr(self, "portal", None)
        if portal is None:
            return qs
        if not portal:
            return qs.none()
        if self.portal_read_all:
            if self.action in READ_ACTIONS or self.action in self.portal_any_record:
                return qs
            return qs.filter(created_by=self.request.user)
        return qs.filter(affiliate=portal)

    def save_kwargs(self, serializer, creating):
        extra = super().save_kwargs(serializer, creating)
        portal = getattr(self, "portal", None)
        if portal:
            self.portal_check(serializer)
            extra.update(self.portal_fields, affiliate=portal)
            if creating and "affiliated_at" in {f.name for f in serializer.Meta.model._meta.fields}:
                extra["affiliated_at"] = timezone.localdate()
        return extra

    def portal_check(self, serializer):
        """Conferências do que o afiliado grava (ex.: o cliente do orçamento é dele)."""
