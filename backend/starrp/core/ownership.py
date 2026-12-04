"""Permissão "só os vinculados a ele" (`<área>.own_only`), por área: com ela, a pessoa vê E altera só os registros
ligados a ela — criou, é a responsável, vendeu, operou, guardou ou acompanha (aba Compartilhamento).

É uma RESTRIÇÃO (quem não tem a permissão vê tudo da área, como antes) e vale na consulta de todo cadastro da API
(`TenantViewSet`): o registro de outra pessoa nem aparece na lista e abrir, editar, excluir ou rodar uma ação nele
dá 404. Administrador da conta e superusuário nunca são restringidos.
"""
import uuid

from django.conf import settings
from django.db.models import Q

# Campos que ligam o registro a um usuário (os que existirem no modelo).
OWNER_FIELDS = ("created_by", "assignee", "seller", "operator", "parked_by", "responsible")
# Áreas onde a restrição faz sentido (registros "de alguém"). Catálogo, configurações e usuários são da conta toda.
AREAS = ("partners", "sales", "cash", "finance", "stock", "logistics", "assets", "inbound_nfe", "service_orders")


def restricted(user, area):
    """A pessoa tem `<área>.own_only` (e não é administradora)?"""
    from starrp.core.permissions import is_account_admin, user_permission_codes

    if not area or area not in AREAS or not getattr(user, "is_authenticated", False) or user.is_superuser:
        return False
    if is_account_admin(user):
        return False
    codes = user_permission_codes(user)
    return "*" not in codes and f"{area}.own_only" in codes


def owner_q(model, user):
    """O filtro "é dela" para o modelo. Sem nenhum campo de dono, só o que ela acompanha."""
    from starrp.models import RecordFollower

    names = {f.name for f in model._meta.concrete_fields
             if f.is_relation and f.related_model is not None
             and f.related_model._meta.label == settings.AUTH_USER_MODEL}
    q = Q()
    for name in OWNER_FIELDS:
        if name in names:
            q |= Q(**{name: user})
    ids = []
    for raw in RecordFollower.all_objects.filter(user=user, entity=model._meta.model_name, deleted_at__isnull=True
                                                 ).values_list("object_id", flat=True):
        try:
            ids.append(uuid.UUID(str(raw)))
        except ValueError:
            continue
    if ids:
        q |= Q(pk__in=ids)
    return q if q else Q(pk__in=[])  # sem dono nem acompanhamento: nada (filtro vazio liberaria tudo)


def scope(qs, user, area):
    return qs.filter(owner_q(qs.model, user)) if restricted(user, area) else qs
