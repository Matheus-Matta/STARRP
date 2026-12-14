"""Tarefas (módulo `boards`): quadros no estilo kanban, com colunas e cartões (tarefas).

- QUADRO (`Board`): o espaço de um time ou projeto. Só os MEMBROS veem o quadro e tudo dentro dele (colunas, tarefas,
  comentários, anexos); quem cria entra como membro e é o dono (só ele arquiva/exclui o quadro e não pode ser tirado).
  Só o dono decide quem entra (membros) e quem mais gerencia (`managers`). Gerenciar = mudar o quadro (nome, cor,
  etiquetas) e as colunas; os outros membros trabalham nos cartões.
  As etiquetas são do quadro (`labels`: [{id, name, color}]).
- COLUNA (`BoardColumn`): a etapa ("A fazer", "Fazendo", "Feito"), com cor própria (`color`; vazio = a do quadro).
  Coluna marcada como `is_done` conclui a tarefa que entra nela (e reabre a que sai).
- TAREFA (`Task`): o cartão. Responsáveis (`assignees`, membros do quadro), prazo (dia e, se quiser, hora), prioridade,
  etiquetas, checklist e comentários (`TaskComment`). O prazo aparece no calendário de quem é membro.
"""
from django.conf import settings
from django.db import models

from starrp.models.base import TenantModel

# Paleta das cores (a tela tem o tom de cada uma no claro e no escuro).
COLORS = ["blue", "green", "orange", "red", "purple", "pink", "teal", "yellow", "gray"]
COLOR_CHOICES = [(c, c) for c in COLORS]


class Board(TenantModel):
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    color = models.CharField(max_length=12, choices=COLOR_CHOICES, default="blue")
    members = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="boards", blank=True,
                                     help_text="Quem vê e trabalha no quadro.")
    managers = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="managed_boards", blank=True,
                                      help_text="Membros que o dono deixou gerenciar o quadro e as colunas.")
    labels = models.JSONField(default=list, blank=True, help_text='Etiquetas: [{"id", "name", "color"}].')
    is_archived = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class BoardColumn(TenantModel):
    board = models.ForeignKey(Board, related_name="columns", on_delete=models.PROTECT)
    name = models.CharField(max_length=80)
    color = models.CharField(max_length=12, choices=COLOR_CHOICES, blank=True, help_text="Vazio = a cor do quadro.")
    position = models.PositiveIntegerField(default=0)
    is_done = models.BooleanField(default=False, help_text="Tarefa que entra nesta coluna fica concluída.")

    class Meta:
        ordering = ["position", "created_at"]

    def __str__(self):
        return f"{self.board} › {self.name}"


class Task(TenantModel):
    class Priority(models.TextChoices):
        LOW = "low", "Baixa"
        NORMAL = "normal", "Normal"
        HIGH = "high", "Alta"
        URGENT = "urgent", "Urgente"

    board = models.ForeignKey(Board, related_name="tasks", on_delete=models.PROTECT)
    column = models.ForeignKey(BoardColumn, related_name="tasks", on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    # Ordem dentro da coluna: número com casas (cartão solto entre 2 e 3 fica com 2,5; sem renumerar a coluna).
    position = models.FloatField(default=0)
    assignees = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="board_tasks", blank=True)
    start_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True, help_text="Dia da entrega (aparece no calendário).")
    due_time = models.TimeField(null=True, blank=True)
    priority = models.CharField(max_length=8, choices=Priority.choices, default=Priority.NORMAL)
    labels = models.JSONField(default=list, blank=True, help_text="Ids das etiquetas do quadro.")
    checklist = models.JSONField(default=list, blank=True, help_text='[{"id", "text", "done"}]')
    completed_at = models.DateTimeField(null=True, blank=True)
    is_archived = models.BooleanField(default=False)
    # Aviso de prazo já mandado (volta a vazio quando o prazo muda).
    reminded_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["position", "created_at"]
        indexes = [models.Index(fields=["account", "board", "column"]), models.Index(fields=["account", "due_date"])]

    def __str__(self):
        return self.title


class TaskComment(TenantModel):
    task = models.ForeignKey(Task, related_name="comments", on_delete=models.CASCADE)
    text = models.TextField()

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"Comentário em {self.task}"
