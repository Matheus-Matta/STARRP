"""Importação de planilha (regras em services/imports/).

GET  /api/v1/imports/                  as importações (as da pessoa; o administrador vê todas)
POST /api/v1/imports/                  multipart: resource, file — guarda e manda o worker ler
GET  /api/v1/imports/catalog/          os cadastros que a pessoa pode importar e os campos de cada um
GET  /api/v1/imports/template/?resource=products    planilha modelo (.xlsx)
GET  /api/v1/imports/<id>/             a importação aberta (as linhas chegam pelo WebSocket /ws/imports/?job=<id>)
POST /api/v1/imports/<id>/rows/        {"rows": [{"id", "values": {campo: texto}}]} — corrige células
POST /api/v1/imports/<id>/rows/add/    linha nova, vazia
POST /api/v1/imports/<id>/rows/remove/ {"ids": [...]}
POST /api/v1/imports/<id>/columns/     {"index", "field"} — diz o que é uma coluna
POST /api/v1/imports/<id>/approve/     grava no sistema as linhas sem erro
POST /api/v1/imports/<id>/reject/      descarta a planilha
"""
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from starrp.core.parsers import ObjectJSONParser
from starrp.core.viewsets import TenantViewSet
from starrp.models import ExportPreset, ImportJob
from starrp.serializers import imports as s
from starrp.services.imports import jobs, template


class ImportJobViewSet(TenantViewSet):
    model = ImportJob
    serializer_class = s.ImportJobSerializer
    permission_code = "imports"  # vale para quem cria em algum cadastro (core/permissions.py)
    http_method_names = ["get", "post", "head", "options"]
    parser_classes = [ObjectJSONParser, FormParser, MultiPartParser]
    filterset_fields = ["status", "resource"]
    search_fields = ["file_name"]
    audit = False  # enviar não muda nada; aprovar e recusar registram em services/imports/jobs.py

    def get_serializer_class(self):
        return s.ImportJobDetailSerializer if self.action in ("retrieve", "create") else s.ImportJobSerializer

    def get_queryset(self):
        if self.action == "list":
            jobs.expire(self.request.account)
        mine = jobs.visible(self.request.user)
        return super().get_queryset().defer("source").select_related("created_by", "approved_by").filter(
            pk__in=mine.order_by().values("pk"))

    @extend_schema(request={"multipart/form-data": s.ImportUploadInput}, responses={201: s.ImportJobDetailSerializer})
    def create(self, request, *args, **kwargs):
        body = s.ImportUploadInput(data=request.data)
        body.is_valid(raise_exception=True)
        job = jobs.start(request.user, request.account, getattr(request, "store", None), body.validated_data["resource"],
                         request.FILES.get("file"))
        return Response(s.ImportJobDetailSerializer(job).data, status=201)

    def _scope_store(self, qs):
        """Trocar de filial no topo não esconde a importação aberta: as filiais permitidas o manager já confere."""
        return qs

    def _changed(self, result):
        job, rows = result
        job.refresh_from_db(fields=["total", "done", "error_count", "status"])
        return Response({"job": s.ImportJobDetailSerializer(job).data, "rows": [s.row_payload(row) for row in rows]})

    @extend_schema(responses=s.ImportResourceSerializer(many=True))
    @action(detail=False, methods=["get"], pagination_class=None, filterset_fields=[], search_fields=[])
    def catalog(self, request):
        return Response([s.resource_payload(item) for item in jobs.allowed(request.user, request.account)])

    @extend_schema(parameters=[OpenApiParameter("resource", str, required=True)],
                   responses={(200, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"): OpenApiTypes.BINARY})
    @action(detail=False, methods=["get"])
    def template(self, request):
        importer = jobs.importer_for(request.query_params.get("resource"), request.user, request.account)
        response = HttpResponse(template.build(importer),
                                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = f'attachment; filename="modelo-{importer.resource.replace("_", "-")}.xlsx"'
        return response

    @extend_schema(request=s.RowsEditInput, responses=s.ImportChangedSerializer)
    @action(detail=True, methods=["post"])
    def rows(self, request, pk=None):
        job, body = self.get_object(), s.RowsEditInput(data=request.data)
        body.is_valid(raise_exception=True)
        return self._changed(jobs.edit(job, request.user, body.validated_data["rows"]))

    @extend_schema(request=None, responses=s.ImportChangedSerializer)
    @action(detail=True, methods=["post"], url_path="rows/add")
    def add_row(self, request, pk=None):
        return self._changed(jobs.add_row(self.get_object(), request.user))

    @extend_schema(request=s.RowsRemoveInput, responses=s.ImportChangedSerializer)
    @action(detail=True, methods=["post"], url_path="rows/remove")
    def remove_rows(self, request, pk=None):
        job, body = self.get_object(), s.RowsRemoveInput(data=request.data)
        body.is_valid(raise_exception=True)
        return self._changed(jobs.remove_rows(job, request.user, body.validated_data["ids"]))

    @extend_schema(request=s.ColumnInput, responses=s.ImportJobDetailSerializer)
    @action(detail=True, methods=["post"])
    def columns(self, request, pk=None):
        job, body = self.get_object(), s.ColumnInput(data=request.data)
        body.is_valid(raise_exception=True)
        job = jobs.set_column(job, request.user, body.validated_data["field"], body.validated_data.get("index"))
        return Response(s.ImportJobDetailSerializer(job).data)

    @extend_schema(request=None, responses=s.ImportJobDetailSerializer)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return Response(s.ImportJobDetailSerializer(jobs.approve(self.get_object(), request.user)).data)

    @extend_schema(request=None, responses=s.ImportJobDetailSerializer)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return Response(s.ImportJobDetailSerializer(jobs.reject(self.get_object(), request.user)).data)


class ExportPresetViewSet(TenantViewSet):
    """GET/POST/PATCH/DELETE /api/v1/export-presets/?resource=produtos — as exportações salvas DA PESSOA.

    Salvar não exporta nada: a exportação passa pela lista, com a permissão dela. Mesmo nome na mesma lista substitui."""

    open_to_account = True  # cada um só vê e mexe nas suas (get_queryset)
    model = ExportPreset
    serializer_class = s.ExportPresetSerializer
    filterset_fields = ["resource"]
    pagination_class = None
    audit = False
    MAX_PER_LIST = 30

    def get_queryset(self):
        return super().get_queryset().filter(created_by=self.request.user)

    def create(self, request, *args, **kwargs):
        body = self.get_serializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        mine = self.get_queryset().filter(resource=data["resource"])
        same = mine.filter(name__iexact=data["name"]).first()
        if same is not None:  # salvar de novo com o mesmo nome atualiza
            update = self.get_serializer(same, data=request.data)
            update.is_valid(raise_exception=True)
            self.perform_update(update)
            return Response(update.data)
        if mine.count() >= self.MAX_PER_LIST:
            from starrp.core.errors import BusinessError

            raise BusinessError(f"O limite é {self.MAX_PER_LIST} exportações salvas por lista.", code="preset_limit")
        self.perform_create(body)
        return Response(body.data, status=201)

    def perform_destroy(self, instance):
        instance.hard_delete()  # preferência pessoal: não precisa ficar guardada
