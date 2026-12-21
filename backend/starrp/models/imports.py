"""Importação de planilha: o arquivo é lido no worker, a pessoa confere e corrige as linhas e só a aprovação grava.

`ImportJob` é a importação (o que aparece na lista) e fica como registro de quem importou o quê. `ImportRow` é uma
linha da planilha: existe só enquanto a pessoa confere e some de verdade quando a importação é aprovada ou recusada.
Regras em `services/imports/`. `ExportPreset`: a exportação que a pessoa salvou para repetir.
"""
from django.db import models

from starrp.models.base import TenantModel, optional_store_fk, user_fk


class ImportJob(TenantModel):
    store_lookup = "store"
    store_shared_when_null = True

    class Status(models.TextChoices):
        READING = "reading", "Lendo a planilha"
        REVIEW = "review", "Aguardando aprovação"
        SAVING = "saving", "Gravando"
        DONE = "done", "Concluída"
        REJECTED = "rejected", "Recusada"
        FAILED = "failed", "Falhou"

    OPEN = (Status.READING, Status.REVIEW, Status.SAVING)
    BUSY = (Status.READING, Status.SAVING)

    resource = models.CharField("Cadastro", max_length=60, help_text="Ex.: products, customers.")
    store = optional_store_fk("+")
    file_name = models.CharField("Arquivo", max_length=200, blank=True)
    # A planilha enviada, só até o worker terminar de ler.
    source = models.BinaryField(null=True, blank=True)
    columns = models.JSONField(default=list, blank=True, help_text="[{index, header, field}]: a coluna e o campo dela.")
    status = models.CharField("Situação", max_length=10, choices=Status.choices, default=Status.READING, db_index=True)
    # Até que linha a etapa atual (ler ou gravar) já chegou. `revision` muda quando as linhas são refeitas.
    cursor = models.PositiveIntegerField(default=0)
    revision = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField("Linhas", default=0)
    done = models.PositiveIntegerField("Feitas", default=0)
    created_count = models.PositiveIntegerField("Criados", default=0)
    updated_count = models.PositiveIntegerField("Atualizados", default=0)
    error_count = models.PositiveIntegerField("Com erro", default=0)
    error = models.CharField("Aviso", max_length=300, blank=True)
    approved_by = user_fk("+")
    finished_at = models.DateTimeField("Fim", null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.file_name or self.resource

    @property
    def percent(self):
        return min(self.done * 100 // self.total, 100) if self.total else 0


class ImportRow(TenantModel):
    store_lookup = "job__store"
    store_shared_when_null = True

    class Action(models.TextChoices):
        CREATE = "create", "Novo"
        UPDATE = "update", "Atualiza"

    class Status(models.TextChoices):
        PENDING = "pending", "Pendente"
        SAVED = "saved", "Gravada"
        FAILED = "failed", "Não gravada"

    job = models.ForeignKey(ImportJob, related_name="rows", on_delete=models.CASCADE)
    position = models.PositiveIntegerField(help_text="Número da linha na planilha.")
    key = models.CharField(max_length=200, blank=True, help_text="O que identifica a linha (acha as repetidas).")
    values = models.JSONField(default=dict, blank=True, help_text="{campo: texto}, como a pessoa vê.")
    raw = models.JSONField(default=dict, blank=True, help_text="{coluna: texto} das colunas sem campo.")
    errors = models.JSONField(default=dict, blank=True)
    notes = models.JSONField(default=dict, blank=True)
    has_error = models.BooleanField(default=False)
    action = models.CharField(max_length=6, choices=Action.choices, default=Action.CREATE)
    status = models.CharField(max_length=7, choices=Status.choices, default=Status.PENDING)

    class Meta:
        ordering = ["position"]
        indexes = [models.Index(fields=["job", "position"]), models.Index(fields=["job", "key"])]

    def __str__(self):
        return f"Linha {self.position}"


class ExportPreset(TenantModel):
    """Uma exportação salva por uma pessoa: as colunas, o formato e os filtros de uma lista, para repetir depois.

    É só da pessoa que salvou (como as preferências da tela); quem exporta continua precisando ver a lista."""

    class Format(models.TextChoices):
        XLSX = "xlsx", "Excel"
        CSV = "csv", "CSV"
        PDF = "pdf", "PDF"

    resource = models.CharField("Lista", max_length=80, help_text="O nome da lista na tela, ex.: produtos.")
    name = models.CharField("Nome", max_length=80)
    format = models.CharField("Formato", max_length=4, choices=Format.choices, default=Format.XLSX)
    columns = models.JSONField(default=list, blank=True, help_text="[{key, label, type?, map?}]")
    filters = models.JSONField(default=dict, blank=True, help_text="{filtro: valor}, como na URL da lista.")

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["created_by", "resource"])]

    def __str__(self):
        return self.name
