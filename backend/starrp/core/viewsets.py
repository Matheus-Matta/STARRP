"""Viewsets-base. Toda view de recurso de conta herda de `TenantViewSet`.

O que ela faz, uma vez para todas:
- o queryset vem do `TenantManager` (já filtrado pela conta e sem excluídos);
- recursos com loja são filtrados pela loja ativa (`X-Store-ID`) ou pela loja
  a que o usuário está preso; cadastros com loja opcional mostram também os
  da rede (store = NULL);
- `?updated_after=` devolve só o que mudou (sincronização incremental do PDV),
  e com `include_deleted=1` inclui as exclusões;
- create/update preenchem conta/loja/autor e gravam auditoria;
- `/bulk/` executa ações em massa nos selecionados (ver `core/bulk.py`).
"""
import re
from collections.abc import Mapping

from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse
from django.utils.dateparse import parse_datetime
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.exceptions import NotFound, ParseError, PermissionDenied, ValidationError

from starrp.core.audit import record_audit
from starrp.core.bulk import BulkActionsMixin
from starrp.models.base import store_scope_q
from starrp.models.system import AuditLog


def _store_field(model):
    try:
        return model._meta.get_field("store")
    except Exception:  # noqa: BLE001 — model sem loja
        return None


NETWORK_MESSAGE = "Este cadastro vale para todas as filiais; só quem acessa a rede pode alterá-lo."


def _is_shared(instance):
    """Vale para a rede (sem filial)? Segue o `store_lookup` (A-11): a regra de promoção é da filial da TABELA dela."""
    model = type(instance)
    field = _store_field(model)
    if field is not None:
        return field.null and instance.store_id is None
    lookup = getattr(model, "store_lookup", None)
    if not lookup or not getattr(model, "store_shared_when_null", False):
        return False
    value = instance
    for name in lookup.split("__"):
        value = getattr(value, name, None)
        if value is None:
            return True
    return False


class TenantViewSet(BulkActionsMixin, viewsets.ModelViewSet):
    model = None
    select_related = ()
    prefetch_related = ()
    permission_code = None
    action_permissions = {}
    audit = True

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        # O router e o gerador de schema leem `queryset` só para saber o model.
        if cls.model is not None:
            cls.queryset = cls.model.all_objects.none()

    # Cadastro em árvore (categoria dentro de categoria): nome do FK para o pai.
    # Liga `?root=1` (só os do topo), `?parent=<id>` (os filhos) e `children_count` em cada linha.
    tree_parent = None

    def get_queryset(self):
        return self._tree(self._base_queryset())

    def _tree(self, qs):
        if not self.tree_parent:
            return qs
        params = self.request.query_params
        qs = qs.annotate(children_count=Count(
            "children", filter=Q(children__deleted_at__isnull=True), distinct=True))
        if params.get("root") in {"1", "true"}:
            qs = qs.filter(**{f"{self.tree_parent}__isnull": True})
        if params.get("parent"):
            qs = qs.filter(**{self.tree_parent: params["parent"]})
        return qs

    def _base_queryset(self):
        if self._wants_deleted():
            qs = self.model.all_objects.filter(account=self.request.account)
            allowed = getattr(self.request, "allowed_store_ids", None)
            q = store_scope_q(self.model, allowed) if allowed is not None else None
            qs = qs.filter(q) if q is not None else qs
        else:
            qs = self.model.objects.all()
        if self.select_related:
            qs = qs.select_related(*self.select_related)
        if self.prefetch_related:
            qs = qs.prefetch_related(*self.prefetch_related)
        return self._scope_owner(self._scope_store(self._delta(qs)))

    def _scope_owner(self, qs):
        """`<área>.own_only`: só os registros vinculados à pessoa (core/ownership.py). Vale para ver E para alterar:
        o que não está aqui dá 404 ao abrir, editar, excluir ou rodar uma ação."""
        from starrp.core import ownership

        return ownership.scope(qs, self.request.user, self.permission_code)

    def _scope_store(self, qs):
        """Recorte pela loja ATIVA (seleção da tela). A SEGURANÇA — só lojas
        permitidas — já veio do manager; aqui é só "mostre esta loja"."""
        store = getattr(self.request, "store", None)
        q = store_scope_q(qs.model, [store.pk]) if store is not None else None
        return qs.filter(q) if q is not None else qs

    def _wants_deleted(self):
        params = self.request.query_params
        return bool(params.get("updated_after")) and params.get("include_deleted") in {"1", "true"}

    def _delta(self, qs):
        raw = self.request.query_params.get("updated_after")
        try:
            moment = parse_datetime(raw) if raw else None
        except ValueError:  # "2026-99-99T00:00:00"
            raise ValidationError({"updated_after": "Data inválida."}) from None
        return qs.filter(updated_at__gt=moment) if moment else qs

    def initial(self, request, *args, **kwargs):
        if request.method in {"POST", "PUT", "PATCH"} and not isinstance(request.data, Mapping):
            raise ParseError("O corpo da requisição precisa ser um objeto JSON.")
        super().initial(request, *args, **kwargs)

    def save_kwargs(self, serializer, creating):
        model = serializer.Meta.model
        names = {f.name for f in model._meta.fields}
        extra = {"updated_by": self.request.user} if "updated_by" in names else {}
        self._check_network(serializer, model, creating)
        if creating:
            extra["account"] = self.request.account
            if "created_by" in names:
                extra["created_by"] = self.request.user
            field = _store_field(model)
            if field is not None and not serializer.validated_data.get("store"):
                store = getattr(self.request, "store", None)
                # Loja opcional vazia = vale para a REDE: só quem acessa todas
                # as lojas cria isso; o usuário de uma filial grava na dele.
                if field.null and not self._restricted():
                    return extra
                if store is None:
                    raise ValidationError({"store": "Selecione a filial (header X-Store-ID)."})
                extra["store"] = store
        return extra

    def _check_network(self, serializer, model, creating):
        """Usuário de filial não transforma o cadastro dela em cadastro da rede (A-12), nem pendura um filho num
        cadastro da rede (A-11)."""
        if not self._restricted():
            return
        data, field = serializer.validated_data, _store_field(model)
        if field is not None:
            if field.null and not creating and "store" in data and data["store"] is None:
                raise PermissionDenied(NETWORK_MESSAGE)
            return
        lookup = getattr(model, "store_lookup", None)
        if lookup and getattr(model, "store_shared_when_null", False):
            parent = data.get(lookup.split("__")[0])
            if parent is not None and _is_shared(parent):
                raise PermissionDenied(NETWORK_MESSAGE)

    def _restricted(self):
        return getattr(self.request, "allowed_store_ids", None) is not None

    def check_writable(self, instance):
        """Usuário de filial não altera cadastro que vale para a rede inteira."""
        if self._restricted() and _is_shared(instance):
            raise PermissionDenied(NETWORK_MESSAGE)

    @transaction.atomic
    def perform_create(self, serializer):
        instance = serializer.save(**self.save_kwargs(serializer, creating=True))
        if self.audit:
            record_audit(action=AuditLog.Action.CREATED, instance=instance, actor=self.request.user, request=self.request,
                         reason=getattr(instance, "history_note", ""))

    @transaction.atomic
    def perform_update(self, serializer):
        from starrp.services import history

        self.check_writable(serializer.instance)
        before = history.snapshot(serializer.instance) if self.audit else {}
        instance = serializer.save(**self.save_kwargs(serializer, creating=False))
        if self.audit:
            # O que mudou vai junto: o histórico mostra "Preço: 50.00 → 55.00".
            # `history_note`: o serializer pode explicar o que mudou fora dos campos (ex.: variantes que saíram).
            record_audit(action=AuditLog.Action.UPDATED, instance=instance, actor=self.request.user, request=self.request,
                         changes={"fields": history.diff(before, instance)}, reason=getattr(instance, "history_note", ""))

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        """Histórico do registro, paginado (`?page=&page_size=`): auditoria + acontecimentos
        do próprio registro (confirmado, conferido, cancelado...). Ver `services/history.py`."""
        from starrp.services import history

        rows = history.events(self.get_object(), request.user)
        page = self.paginate_queryset(rows)
        return self.get_paginated_response(page) if page is not None else Response(rows)

    # ── Abas comuns do formulário: Documentos e Compartilhamento (ver `services/records.py`). ─────────────────
    # Tudo passa pelo `get_object()` deste cadastro: conta, filial e permissão de ver já conferidas.

    def _record(self):
        # Só cadastro com permissão própria (`permission_code`): a view aberta à conta confere por dentro o que
        # cada ação dela pode, e estas ações não saberiam (S-09).
        if not getattr(self, "permission_code", None):
            raise NotFound("Este cadastro não tem documentos nem compartilhamento.")
        instance = self.get_object()
        if not hasattr(instance, "account_id"):
            raise NotFound("Este cadastro não tem documentos nem compartilhamento.")
        return instance

    @action(detail=True, methods=["get", "post"], url_path="documents")
    def documents(self, request, pk=None):
        """GET: os documentos anexados. POST (multipart): file, note? — anexa um arquivo."""
        from starrp.services import records

        instance = self._record()
        if request.method == "GET":
            return Response([records.serialize_document(row) for row in records.documents(instance)])
        self.check_writable(instance)
        row = records.add_document(instance, request.FILES.get("file"), request.user, note=request.data.get("note", ""))
        return Response(records.serialize_document(row), status=201)

    @action(detail=True, methods=["get"], url_path=r"documents/(?P<doc>[0-9a-f-]{36})")
    def document_file(self, request, pk=None, doc=None):
        """O arquivo, só pela API (pasta privada). PDF/imagem abrem no navegador; o resto baixa."""
        from starrp.services import attachments, records

        row = records.document(self._record(), doc)
        inline = attachments.extension(row.name) in attachments.INLINE and request.query_params.get("download") != "1"
        response = FileResponse(row.file.open("rb"), as_attachment=not inline, filename=row.name,
                                content_type=row.content_type or "application/octet-stream")
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
        response["Cache-Control"] = "private, no-store"
        return response

    @action(detail=True, methods=["post"], url_path=r"documents/(?P<doc>[0-9a-f-]{36})/remove")
    def remove_document(self, request, pk=None, doc=None):
        from starrp.services import records

        instance = self._record()
        self.check_writable(instance)
        records.remove_document(instance, records.document(instance, doc), request.user)
        return Response(status=204)

    @action(detail=True, methods=["get", "post"], url_path="sharing")
    def sharing(self, request, pk=None):
        """GET: quem criou/alterou, responsável, quem acompanha e as pessoas da conta.
        POST: {"responsible"?: id|null, "followers"?: [ids], "tags"?: [nomes], "resource"?: nome da tela (link do aviso)}."""
        from starrp.services import records

        instance = self._record()
        if request.method == "GET":
            return Response(records.sharing(instance))
        data = request.data
        name = str(data.get("resource") or "")
        url = f"/cadastros/{name}/{instance.pk}" if re.fullmatch(r"[a-z0-9-]{1,60}", name) else ""
        responsible = {"id": data.get("responsible")} if "responsible" in data else None
        return Response(records.share(instance, request.user, responsible=responsible,
                                      followers=data.get("followers") if "followers" in data else None,
                                      tags=data.get("tags") if "tags" in data else None,
                                      label=str(instance)[:120], url=url))

    @transaction.atomic
    def perform_destroy(self, instance):
        self.check_writable(instance)
        instance.delete()
        if self.audit:
            record_audit(action=AuditLog.Action.DELETED, instance=instance, actor=self.request.user, request=self.request)


class SystemDataViewSet(TenantViewSet):
    """Cadastro FIXO do sistema (formas de pagamento, perfis fiscais): a conta lê e ajusta
    (ativar, taxa, prazo), mas criar e excluir — inclusive a exclusão em massa — é só do
    superusuário (admin do Django). Os dados nascem com a conta (`services/system_data.py`)."""

    SYSTEM_MESSAGE = "Cadastro fixo do sistema: só o suporte cria ou exclui."

    def _require_superuser(self):
        if not self.request.user.is_superuser:
            raise PermissionDenied(self.SYSTEM_MESSAGE)

    def perform_create(self, serializer):
        self._require_superuser()
        super().perform_create(serializer)

    def perform_destroy(self, instance):
        self._require_superuser()
        super().perform_destroy(instance)

    def _available(self, model):
        names = super()._available(model)
        return names if self.request.user.is_superuser else [n for n in names if n != "delete"]


class ReadOnlyTenantViewSet(TenantViewSet):
    http_method_names = ["get", "head", "options"]
