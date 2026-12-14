"""Tarefas (módulo `boards`) e a lista de pessoas da conta. Regras em services/boards.py.

    /boards/                         quadros de que a pessoa é membro; GET {id}/full/ (colunas + tarefas, para o kanban);
                                     POST {id}/columns-order/ {ids}
    /boards/columns/                 colunas (do quadro de que é membro)
    /boards/tasks/                   tarefas; POST {id}/move/ {column, index}; GET/POST {id}/comments/;
                                     DELETE {id}/comments/{comentário}/ (só o autor); documentos (anexos) como em
                                     todo cadastro
    /people/                         pessoas ativas da conta (id e nome): escolher membros, responsáveis e quem avisar

Sem permissão por área: quem tem o módulo cria os próprios quadros, e cada quadro só é visto pelos membros
(`open_to_account`: a membresia é conferida no queryset, então abrir/alterar o que não é seu dá 404).
"""
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from starrp.core.errors import BusinessError
from starrp.core.serializers import TenantSerializer
from starrp.core.viewsets import TenantViewSet
from starrp.models import Board, BoardColumn, Module, Notification, Task, TaskComment
from starrp.services import boards, notifications
from starrp.services.records import _people, _user

User = get_user_model()


def _people_of(users):
    return [{"id": u.pk, "name": _user(u)} for u in users]


# ── Pessoas da conta ─────────────────────────────────────────────────────────────────────────────────────────


class PersonSerializer(serializers.Serializer):
    id = serializers.IntegerField(source="pk")
    name = serializers.SerializerMethodField()

    def get_name(self, obj):
        return _user(obj)


class PeopleViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Quem trabalha na conta (só id e nome): para escolher membros do quadro, responsáveis e quem avisar."""

    open_to_account = True
    serializer_class = PersonSerializer
    search_fields = ["first_name", "last_name", "username"]
    filterset_fields = []

    def get_queryset(self):
        return _people(self.request.account.pk).order_by("first_name", "last_name", "username")


# ── Quadros ──────────────────────────────────────────────────────────────────────────────────────────────────


class BoardSerializer(TenantSerializer):
    member_list = serializers.SerializerMethodField()
    owner = serializers.IntegerField(source="created_by_id", read_only=True)
    owner_name = serializers.SerializerMethodField()
    is_owner = serializers.SerializerMethodField()
    can_manage = serializers.SerializerMethodField()
    open_count = serializers.IntegerField(read_only=True, default=0)
    done_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Board
        fields = "__all__"

    def get_member_list(self, obj):
        return _people_of(obj.members.all())

    def get_owner_name(self, obj):
        return _user(obj.created_by)

    def get_is_owner(self, obj):
        request = self.context.get("request")
        return bool(request and obj.created_by_id == request.user.pk)

    def get_can_manage(self, obj):
        request = self.context.get("request")
        return bool(request and (obj.created_by_id == request.user.pk
                                 or any(u.pk == request.user.pk for u in obj.managers.all())))

    def validate_labels(self, value):
        return boards.clean_labels(value)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        user = self.context["request"].user
        if self.instance is not None:
            board, owner = self.instance, self.instance.created_by_id
            if not boards.can_manage(board, user):
                raise PermissionDenied("Só o dono do quadro (ou quem ele deixou gerenciar) muda o quadro.")
            for name in ("members", "managers"):
                if name in attrs and {u.pk for u in attrs[name]} != set(getattr(board, name).values_list("pk", flat=True)) \
                        and owner != user.pk:
                    raise serializers.ValidationError({name: "Só o dono do quadro escolhe quem participa e quem gerencia."})
            if "members" in attrs and owner not in {u.pk for u in attrs["members"]}:
                raise serializers.ValidationError({"members": "O dono do quadro não sai dos membros."})
            if "is_archived" in attrs and attrs["is_archived"] != board.is_archived and owner != user.pk:
                raise serializers.ValidationError({"is_archived": "Só o dono arquiva ou reabre o quadro."})
            members = {u.pk for u in attrs["members"]} if "members" in attrs else \
                set(board.members.values_list("pk", flat=True))
        else:
            members = {u.pk for u in attrs.get("members", [])} | {user.pk}
        if "managers" in attrs:
            # Quem gerencia precisa ser membro; o dono já gerencia (não precisa estar na lista).
            attrs["managers"] = [u for u in attrs["managers"] if u.pk in members and u.pk != (
                self.instance.created_by_id if self.instance is not None else user.pk)]
        return attrs


class BoardColumnSerializer(TenantSerializer):
    task_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = BoardColumn
        fields = "__all__"
        read_only_fields = ["position"]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        user = self.context["request"].user
        if self.instance is not None:
            attrs.pop("board", None)  # coluna não muda de quadro
            board = self.instance.board
        else:
            board = attrs["board"]
            if not board.members.filter(pk=user.pk).exists():
                raise serializers.ValidationError({"board": "Quadro não encontrado."})
        if not boards.can_manage(board, user):
            raise PermissionDenied("Só o dono do quadro (ou quem ele deixou gerenciar) muda as colunas.")
        return attrs


class TaskSerializer(TenantSerializer):
    assignee_list = serializers.SerializerMethodField()
    created_by_name = serializers.SerializerMethodField()
    board_name = serializers.CharField(source="board.name", read_only=True)
    column_name = serializers.CharField(source="column.name", read_only=True)
    comment_count = serializers.IntegerField(read_only=True, default=0)
    check_total = serializers.SerializerMethodField()
    check_done = serializers.SerializerMethodField()
    board = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = Task
        fields = "__all__"
        read_only_fields = ["position", "completed_at"]

    def get_assignee_list(self, obj):
        return _people_of(obj.assignees.all())

    def get_created_by_name(self, obj):
        return _user(obj.created_by)

    def get_check_total(self, obj):
        return len(obj.checklist or [])

    def get_check_done(self, obj):
        return sum(1 for i in obj.checklist or [] if i.get("done"))

    def validate_checklist(self, value):
        return boards.clean_checklist(value)

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Escreva o título da tarefa.")
        return value

    def validate(self, attrs):
        # Responsável se confere pelos membros do quadro (abaixo), não pela regra geral de usuário da conta: esta
        # recusa o superusuário, que pode ser dono/membro do quadro (criou-o) e já aparece nele.
        assignees = attrs.pop("assignees", None)
        attrs = super().validate(attrs)
        if assignees is not None:
            attrs["assignees"] = assignees
        user = self.context["request"].user
        column = attrs.get("column") or getattr(self.instance, "column", None)
        if column is None:
            raise serializers.ValidationError({"column": "Escolha a coluna."})
        board = column.board
        if column.deleted_at or not board.members.filter(pk=user.pk).exists():
            raise serializers.ValidationError({"column": "Coluna não encontrada."})
        if self.instance is not None and column.board_id != self.instance.board_id:
            raise serializers.ValidationError({"column": "A tarefa não muda de quadro."})
        if "assignees" in attrs:
            members = set(board.members.values_list("pk", flat=True))
            outsiders = [_user(u) for u in attrs["assignees"] if u.pk not in members]
            if outsiders:
                raise serializers.ValidationError(
                    {"assignees": f"Só membros do quadro podem ser responsáveis: {', '.join(outsiders)} não é membro."})
        if "labels" in attrs:
            attrs["labels"] = boards.clean_task_labels(board, attrs["labels"])
        if attrs.get("due_time") and not (attrs.get("due_date") or getattr(self.instance, "due_date", None)):
            raise serializers.ValidationError({"due_date": "Escolha o dia do prazo (a hora sozinha não vale)."})
        attrs["board"] = board
        return attrs


class _BoardsViewSet(TenantViewSet):
    open_to_account = True
    required_module = Module.BOARDS


class BoardViewSet(_BoardsViewSet):
    model = Board
    serializer_class = BoardSerializer
    filterset_fields = ["is_archived"]
    search_fields = ["name", "description"]
    ordering_fields = ["name", "created_at", "updated_at"]
    bulk_disabled = ("delete",)

    def get_queryset(self):
        live = Q(tasks__deleted_at__isnull=True, tasks__is_archived=False)
        qs = Board.objects.select_related("created_by").prefetch_related("members", "managers").annotate(
            open_count=Count("tasks", filter=live & Q(tasks__completed_at__isnull=True), distinct=True),
            done_count=Count("tasks", filter=live & Q(tasks__completed_at__isnull=False), distinct=True))
        if "is_archived" not in self.request.query_params and self.action == "list":
            qs = qs.filter(is_archived=False)
        return boards.visible_boards(qs, self.request.user)

    @transaction.atomic
    def perform_create(self, serializer):
        super().perform_create(serializer)
        boards.setup_board(serializer.instance, self.request.user)

    @transaction.atomic
    def perform_update(self, serializer):
        before = set(serializer.instance.members.values_list("pk", flat=True))
        super().perform_update(serializer)
        board = serializer.instance
        after = set(board.members.values_list("pk", flat=True))
        if before - after:
            board.managers.remove(*(before - after))  # quem saiu do quadro deixa de gerenciar
        for task in Task.all_objects.filter(board=board, assignees__pk__in=before - after).distinct():
            task.assignees.remove(*(before - after))  # quem saiu do quadro deixa de ser responsável
        for person in _people(board.account_id).filter(pk__in=after - before).exclude(pk=self.request.user.pk):
            notifications.send(account=board.account, recipient=person, category=Notification.Category.TASKS,
                               title=f"{_user(self.request.user)} adicionou você a um quadro", body=board.name,
                               url=boards.board_url(board.pk), entity="board", object_id=board.pk)

    def perform_destroy(self, instance):
        if instance.created_by_id != self.request.user.pk:
            raise PermissionDenied("Só o dono exclui o quadro.")
        super().perform_destroy(instance)

    @action(detail=True, methods=["get"])
    def full(self, request, pk=None):
        """O quadro para o kanban: colunas na ordem e as tarefas abertas de cada uma (`?archived=1`: as arquivadas)."""
        board = self.get_object()
        archived = request.query_params.get("archived") in {"1", "true"}
        tasks = Task.objects.filter(board=board, is_archived=archived, column__deleted_at__isnull=True) \
            .select_related("created_by", "column", "board").prefetch_related("assignees") \
            .annotate(comment_count=Count("comments", filter=Q(comments__deleted_at__isnull=True)))
        columns = BoardColumn.objects.filter(board=board)
        data = BoardSerializer(board, context=self.get_serializer_context()).data
        task_rows = TaskSerializer(tasks, many=True, context=self.get_serializer_context()).data
        return Response({"board": data, "columns": BoardColumnSerializer(columns, many=True).data, "tasks": task_rows})

    @action(detail=True, methods=["post"], url_path="columns-order")
    def columns_order(self, request, pk=None):
        board = self.get_object()
        if not boards.can_manage(board, request.user):
            raise PermissionDenied("Só o dono do quadro (ou quem ele deixou gerenciar) muda as colunas.")
        ids = request.data.get("ids")
        if not isinstance(ids, list):
            raise BusinessError({"ids": ["Mande a lista de colunas na ordem nova."]})
        boards.reorder_columns(board, ids, request.user)
        return Response(BoardColumnSerializer(BoardColumn.objects.filter(board=board), many=True).data)


class BoardColumnViewSet(_BoardsViewSet):
    model = BoardColumn
    serializer_class = BoardColumnSerializer
    filterset_fields = ["board"]
    bulk_disabled = ("delete",)

    def get_queryset(self):
        qs = BoardColumn.objects.annotate(task_count=Count(
            "tasks", filter=Q(tasks__deleted_at__isnull=True, tasks__is_archived=False)))
        return boards.visible_columns(qs, self.request.user)

    def perform_create(self, serializer):
        serializer.validated_data["position"] = boards.next_column_position(serializer.validated_data["board"])
        super().perform_create(serializer)

    def perform_update(self, serializer):
        super().perform_update(serializer)
        column = serializer.instance
        for task in Task.all_objects.filter(column=column, deleted_at__isnull=True):  # marcou/desmarcou "concluída"
            before = task.completed_at
            boards.sync_done(task)
            if task.completed_at != before:
                task.save(update_fields=["completed_at", "updated_at"])

    def perform_destroy(self, instance):
        if not boards.can_manage(instance.board, self.request.user):
            raise PermissionDenied("Só o dono do quadro (ou quem ele deixou gerenciar) muda as colunas.")
        if Task.all_objects.filter(column=instance, deleted_at__isnull=True, is_archived=False).exists():
            raise BusinessError("Mova ou arquive as tarefas desta coluna antes de excluí-la.", code="column_not_empty")
        if BoardColumn.all_objects.filter(board=instance.board, deleted_at__isnull=True).count() <= 1:
            raise BusinessError("O quadro precisa de pelo menos uma coluna.", code="last_column")
        super().perform_destroy(instance)


class TaskViewSet(_BoardsViewSet):
    model = Task
    serializer_class = TaskSerializer
    filterset_fields = {"board": ["exact"], "column": ["exact"], "assignees": ["exact"], "priority": ["exact"],
                        "is_archived": ["exact"], "due_date": ["gte", "lte", "exact"]}
    search_fields = ["title", "description"]
    ordering_fields = ["due_date", "created_at", "updated_at", "priority", "title"]
    bulk_disabled = ("delete",)

    def get_queryset(self):
        qs = Task.objects.select_related("board", "column", "created_by").prefetch_related("assignees") \
            .annotate(comment_count=Count("comments", filter=Q(comments__deleted_at__isnull=True)))
        if self.request.query_params.get("mine") in {"1", "true"}:
            qs = qs.filter(assignees=self.request.user)
        return boards.visible_tasks(qs, self.request.user)

    def perform_create(self, serializer):
        column = serializer.validated_data["column"]
        serializer.validated_data["position"] = boards.end_position(column)
        serializer.validated_data["completed_at"] = None
        super().perform_create(serializer)
        task = serializer.instance
        boards.sync_done(task)
        if task.completed_at:
            task.save(update_fields=["completed_at"])
        boards.notify_assigned(task, [u.pk for u in task.assignees.all()], self.request.user)

    def perform_update(self, serializer):
        task = serializer.instance
        before = {"assignees": set(task.assignees.values_list("pk", flat=True)), "column": task.column_id,
                  "due": (task.due_date, task.due_time), "archived": task.is_archived}
        data = serializer.validated_data
        if "column" in data and data["column"].pk != before["column"]:
            data["position"] = boards.end_position(data["column"])
        if (data.get("due_date", task.due_date), data.get("due_time", task.due_time)) != before["due"]:
            data["reminded_at"] = None  # prazo novo: um aviso novo (no validated_data: o update relê a linha)
        if before["archived"] and data.get("is_archived") is False and task.column.deleted_at:
            first = BoardColumn.objects.filter(board=task.board).first()  # a coluna dela sumiu: volta na primeira
            data["column"], data["position"] = first, boards.end_position(first)
        super().perform_update(serializer)
        task = serializer.instance
        before_done = task.completed_at
        boards.sync_done(task)
        if task.completed_at != before_done:
            task.save(update_fields=["completed_at"])
        added = set(task.assignees.values_list("pk", flat=True)) - before["assignees"]
        boards.notify_assigned(task, added, self.request.user)

    # Anexos: a membresia já está no queryset (quem não é membro recebe 404); compartilhamento não se aplica.
    def _record(self):
        return self.get_object()

    def sharing(self, request, pk=None):
        raise NotFound("Tarefa não tem compartilhamento: quem vê é quem é membro do quadro.")

    @action(detail=True, methods=["post"])
    def move(self, request, pk=None):
        task = self.get_object()
        column = BoardColumn.objects.filter(pk=request.data.get("column"), board=task.board).first()
        if column is None:
            raise BusinessError({"column": ["Coluna não encontrada."]}, code="invalid_column")
        try:
            index = int(request.data.get("index", 0))
        except (TypeError, ValueError):
            raise BusinessError({"index": ["Posição inválida."]}) from None
        with transaction.atomic():
            boards.move(task, column, index, request.user)
        return Response(TaskSerializer(self.get_queryset().get(pk=task.pk), context=self.get_serializer_context()).data)

    @action(detail=True, methods=["get", "post"])
    def comments(self, request, pk=None):
        task = self.get_object()
        if request.method == "POST":
            text = str(request.data.get("text") or "").strip()
            if not text:
                raise BusinessError({"text": ["Escreva o comentário."]})
            if len(text) > boards.MAX_COMMENT:
                raise BusinessError({"text": [f"Até {boards.MAX_COMMENT} caracteres."]})
            comment = TaskComment.all_objects.create(account=request.account, task=task, text=text,
                                                     created_by=request.user, updated_by=request.user)
            boards.notify_comment(comment, request.user)
        rows = TaskComment.all_objects.filter(task=task, deleted_at__isnull=True).select_related("created_by")
        return Response([{"id": str(c.pk), "text": c.text, "author": c.created_by_id, "author_name": _user(c.created_by),
                          "created_at": c.created_at, "mine": c.created_by_id == request.user.pk} for c in rows],
                        status=201 if request.method == "POST" else 200)

    @action(detail=True, methods=["delete"], url_path=r"comments/(?P<comment>[0-9a-f-]{36})")
    def remove_comment(self, request, pk=None, comment=None):
        task = self.get_object()
        row = TaskComment.all_objects.filter(task=task, pk=comment, deleted_at__isnull=True).first()
        if row is None:
            raise NotFound("Comentário não encontrado.")
        if row.created_by_id != request.user.pk:
            raise PermissionDenied("Só quem escreveu apaga o comentário.")
        row.delete()
        return Response(status=204)
