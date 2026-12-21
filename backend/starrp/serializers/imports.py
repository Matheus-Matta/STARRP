"""Importação de planilha: a lista, a importação aberta e o que a tela manda de volta (ver services/imports/)."""
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from starrp.models import ExportPreset, ImportJob, ImportRow
from starrp.services.imports.importers import IMPORTERS
from starrp.services.imports.reader import MAX_ROWS


class ImportFieldSerializer(serializers.Serializer):
    """Um campo que a planilha pode trazer."""

    name = serializers.CharField()
    label = serializers.CharField()
    kind = serializers.CharField()
    required = serializers.BooleanField()
    hint = serializers.CharField()
    options = serializers.ListField(child=serializers.CharField())


class ImportColumnSerializer(serializers.Serializer):
    index = serializers.IntegerField()
    header = serializers.CharField()
    field = serializers.CharField(allow_blank=True, help_text="Vazio = coluna ignorada.")


class ImportResourceSerializer(serializers.Serializer):
    resource = serializers.CharField()
    label = serializers.CharField()
    max_rows = serializers.IntegerField()
    fields = ImportFieldSerializer(many=True)


def fields_of(importer):
    return [{"name": f.name, "label": f.label, "kind": f.kind, "required": f.required, "hint": f.hint,
             "options": list(f.choices.values()) or (["Sim", "Não"] if f.kind == "boolean" else [])} for f in importer.fields]


def resource_payload(importer):
    return {"resource": importer.resource, "label": importer.label, "max_rows": MAX_ROWS, "fields": fields_of(importer)}


class ImportJobSerializer(serializers.ModelSerializer):
    resource_label = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    percent = serializers.IntegerField(read_only=True)
    created_by_name = serializers.SerializerMethodField()
    approved_by_name = serializers.SerializerMethodField()

    class Meta:
        model = ImportJob
        fields = ["id", "resource", "resource_label", "file_name", "store", "status", "status_display", "total", "done",
                  "percent", "created_count", "updated_count", "error_count", "error", "created_by_name",
                  "approved_by_name", "created_at", "finished_at"]
        read_only_fields = fields

    def get_resource_label(self, obj) -> str:
        importer = IMPORTERS.get(obj.resource)
        return importer.label if importer else obj.resource

    def _name(self, user):
        return (user.get_full_name() or user.username) if user else ""

    def get_created_by_name(self, obj) -> str:
        return self._name(obj.created_by)

    def get_approved_by_name(self, obj) -> str:
        return self._name(obj.approved_by)


class ImportJobDetailSerializer(ImportJobSerializer):
    """A importação aberta: com as colunas da planilha e os campos que o cadastro aceita."""

    columns = ImportColumnSerializer(many=True, read_only=True)
    accepts = serializers.SerializerMethodField()

    class Meta(ImportJobSerializer.Meta):
        fields = [*ImportJobSerializer.Meta.fields, "columns", "accepts"]
        read_only_fields = fields

    @extend_schema_field(ImportFieldSerializer(many=True))
    def get_accepts(self, obj):
        importer = IMPORTERS.get(obj.resource)
        return fields_of(importer) if importer else []


class ImportRowSerializer(serializers.ModelSerializer):
    values = serializers.DictField(child=serializers.CharField(), help_text="{campo: texto}.")
    raw = serializers.DictField(child=serializers.CharField(), help_text="{índice da coluna: texto} das ignoradas.")
    errors = serializers.DictField(child=serializers.CharField(), help_text="`_` e `_repeated` são da linha toda.")
    notes = serializers.DictField(child=serializers.CharField())
    at = serializers.DateTimeField(source="updated_at", help_text="Versão da linha: a tela ignora a mais antiga.")

    class Meta:
        model = ImportRow
        fields = ["id", "position", "values", "raw", "errors", "notes", "action", "status", "at"]


def row_payload(row):
    """O mesmo do serializer, direto: são milhares de linhas pelo WebSocket."""
    return {"id": str(row.pk), "position": row.position, "values": row.values, "raw": row.raw, "errors": row.errors,
            "notes": row.notes, "action": row.action, "status": row.status, "at": row.updated_at.isoformat()}


class ImportChangedSerializer(serializers.Serializer):
    """Resposta de quem mexe nas linhas: a importação e todas as linhas que mudaram (as repetidas também)."""

    job = ImportJobDetailSerializer()
    rows = ImportRowSerializer(many=True)


class ImportUploadInput(serializers.Serializer):
    resource = serializers.CharField(max_length=60)
    file = serializers.FileField(required=False)


class RowChangeInput(serializers.Serializer):
    id = serializers.UUIDField()
    values = serializers.DictField(child=serializers.CharField(allow_blank=True, allow_null=True, trim_whitespace=False,
                                                               max_length=4000))


class RowsEditInput(serializers.Serializer):
    rows = RowChangeInput(many=True, allow_empty=False, max_length=500)


class RowsRemoveInput(serializers.Serializer):
    ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False, max_length=MAX_ROWS)


class ColumnInput(serializers.Serializer):
    index = serializers.IntegerField(required=False, allow_null=True, min_value=0, help_text="Vazio = coluna nova.")
    field = serializers.CharField(allow_blank=True, max_length=60, help_text="Vazio = ignorar a coluna.")


MAX_FILTERS = 40


class ExportColumnSerializer(serializers.Serializer):
    key = serializers.CharField(max_length=120)
    label = serializers.CharField(max_length=120, allow_blank=True)
    type = serializers.CharField(max_length=30, allow_blank=True, required=False)
    map = serializers.DictField(child=serializers.CharField(allow_blank=True, max_length=200), required=False)


class ExportPresetSerializer(serializers.ModelSerializer):
    """A exportação salva. Colunas e filtros são conferidos de novo a cada exportação (`core/bulk.py`): aqui só o tamanho."""

    columns = ExportColumnSerializer(many=True, allow_empty=False, max_length=60)
    filters = serializers.DictField(child=serializers.CharField(allow_blank=True, max_length=500), required=False)

    class Meta:
        model = ExportPreset
        fields = ["id", "resource", "name", "format", "columns", "filters", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_filters(self, value):
        if len(value) > MAX_FILTERS:
            raise serializers.ValidationError("Filtros demais.")
        # Paginação não é filtro: a exportação vai sempre do começo ao fim.
        return {key[:80]: text for key, text in value.items() if key not in ("page", "page_size")}
