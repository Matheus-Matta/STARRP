"""Partes comuns a QUALQUER registro (aba "Documentos" e "Compartilhamento" do formulário).

O registro é apontado como na auditoria: `entity` (nome do model, ex.: "customer") + `object_id`. Quem lê e grava
passa SEMPRE pelo viewset do próprio registro (`get_object()` já recorta conta, filial e permissão), então estas
tabelas nunca são consultadas sozinhas pela API.
"""
import uuid
from pathlib import Path

from django.db import models

from starrp.core.secrets import private_storage
from starrp.models.base import TenantModel, user_fk


def record_attachment_path(_instance, filename):
    """Nome aleatório na pasta PRIVADA (nunca servida por /media/): o nome original fica só no banco."""
    return f"records/{uuid.uuid4().hex}{Path(filename).suffix.lower()[:10]}"


class RecordAttachment(TenantModel):
    """Arquivo anexado a um registro (contrato do cliente, foto do produto, laudo...). Só sai pela API."""

    entity = models.CharField(max_length=80)
    object_id = models.CharField(max_length=64)
    file = models.FileField(upload_to=record_attachment_path, storage=private_storage, max_length=200)
    name = models.CharField(max_length=200)
    content_type = models.CharField(max_length=100, blank=True)
    size = models.PositiveIntegerField(default=0)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["account", "entity", "object_id"], name="record_att_target_idx")]

    def __str__(self):
        return self.name


class RecordFollower(TenantModel):
    """Quem cuida do registro: um responsável e quem acompanha. Não muda quem pode VER (isso é do cargo)."""

    class Role(models.TextChoices):
        RESPONSIBLE = "responsible", "Responsável"
        FOLLOWER = "follower", "Acompanha"

    entity = models.CharField(max_length=80)
    object_id = models.CharField(max_length=64)
    user = user_fk("+")
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.FOLLOWER)

    class Meta:
        ordering = ["role", "created_at"]
        indexes = [models.Index(fields=["account", "entity", "object_id"], name="record_follow_target_idx")]
