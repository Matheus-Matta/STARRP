"""Tarefas (quadros kanban, só para os membros) e a agenda (eventos só de quem criou e de quem foi marcado), com o
calendário que junta eventos, prazos das tarefas e férias, e os lembretes."""
from datetime import timedelta

from django.utils import timezone

from starrp.models import Notification, Task
from starrp.services import agenda, boards
from starrp.services.provisioning import create_account

B = "/api/v1/boards/"
COL = "/api/v1/boards/columns/"
T = "/api/v1/boards/tasks/"
EV = "/api/v1/agenda/events/"
FEED = "/api/v1/agenda/feed/"


def _on(ctx):
    ctx.account.extra_modules = ["boards", "hr"]
    ctx.account.save()


def _board(ctx, user=None, **extra):
    r = ctx.client(user).post(B, {"name": "Lançamento da coleção", **extra}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def _full(ctx, board, user=None):
    return ctx.client(user).get(f"{B}{board['id']}/full/").json()


def _notes(user, category):
    return list(Notification.all_objects.filter(recipient=user, category=category).values_list("title", flat=True))


# ── Quadros ──────────────────────────────────────────────────────────────────────────────────────────────────


def test_modulo_e_quadro_novo_com_colunas(ctx):
    assert ctx.client().get(B).status_code == 403
    _on(ctx)
    board = _board(ctx)
    assert board["is_owner"] and [m["id"] for m in board["member_list"]] == [ctx.admin.pk]
    full = _full(ctx, board)
    assert [(c["name"], c["is_done"]) for c in full["columns"]] == [("A fazer", False), ("Fazendo", False), ("Feito", True)]


def test_so_os_membros_veem_o_quadro_e_as_tarefas(ctx):
    _on(ctx)
    ana, bia = ctx.user("ana", "seller"), ctx.user("bia", "seller")
    board = _board(ctx)
    todo = _full(ctx, board)["columns"][0]
    task = ctx.client().post(T, {"column": todo["id"], "title": "Fotos"}, format="json").json()
    api = ctx.client(ana)
    assert api.get(B).json()["count"] == 0
    assert api.get(f"{B}{board['id']}/").status_code == 404
    assert api.get(f"{T}{task['id']}/").status_code == 404
    assert api.post(T, {"column": todo["id"], "title": "x"}, format="json").status_code == 400
    assert api.get(FEED, {"start": "2026-01-01", "end": "2026-01-31"}).status_code == 200

    r = ctx.client().patch(f"{B}{board['id']}/", {"members": [ctx.admin.pk, ana.pk]}, format="json")
    assert r.status_code == 200, r.json()
    assert "adicionou você a um quadro" in _notes(ana, "tasks")[0]
    assert api.get(B).json()["count"] == 1 and api.get(f"{T}{task['id']}/").status_code == 200
    assert ctx.client(bia).get(f"{T}{task['id']}/").status_code == 404
    # O dono não sai e só ele exclui.
    r = ctx.client().patch(f"{B}{board['id']}/", {"members": [ana.pk]}, format="json")
    assert r.status_code == 400 and "dono" in str(r.json())
    assert api.delete(f"{B}{board['id']}/").status_code == 403
    assert api.patch(f"{B}{board['id']}/", {"is_archived": True}, format="json").status_code == 403  # membro não muda o quadro
    # Quem não é da conta não entra.
    other_account, _store, outsider = create_account(name="Outra", admin_username="outra", admin_password="senha123")
    r = ctx.client().patch(f"{B}{board['id']}/", {"members": [ctx.admin.pk, outsider.pk]}, format="json")
    assert r.status_code == 400


def test_tarefa_responsavel_mover_e_concluir(ctx):
    _on(ctx)
    ana, bia = ctx.user("ana", "seller"), ctx.user("bia", "seller")
    board = _board(ctx, members=[ana.pk], labels=[{"name": "Urgente", "color": "red"}, {"name": "", "color": "x"}])
    labels = ctx.client().get(f"{B}{board['id']}/").json()["labels"]
    assert len(labels) == 2 and labels[1]["color"] == "gray"
    todo, doing, done = _full(ctx, board)["columns"]
    r = ctx.client().post(T, {"column": todo["id"], "title": "Vitrine", "assignees": [bia.pk]}, format="json")
    assert r.status_code == 400 and "membro" in str(r.json())
    r = ctx.client().post(T, {"column": todo["id"], "title": "Vitrine", "assignees": [ana.pk], "labels": [labels[0]["id"], "zz"],
                              "checklist": [{"text": "Comprar manequim"}, {"text": "Montar", "done": True}]}, format="json")
    assert r.status_code == 201, r.json()
    first = r.json()
    assert first["labels"] == [labels[0]["id"]] and first["check_total"] == 2 and first["check_done"] == 1
    assert first["board"] == board["id"]
    assert "atribuiu uma tarefa a você" in _notes(ana, "tasks")[0]
    second = ctx.client().post(T, {"column": todo["id"], "title": "Preços"}, format="json").json()
    assert second["position"] > first["position"]
    r = ctx.client().post(T, {"column": todo["id"], "title": "  "}, format="json")
    assert r.status_code == 400 and "title" in r.json()["error"]["message"]

    # Arrastar "Preços" para o topo e "Vitrine" para "Feito" (conclui) e de volta (reabre).
    moved = ctx.client(ana).post(f"{T}{second['id']}/move/", {"column": todo["id"], "index": 0}, format="json").json()
    assert moved["position"] < first["position"]
    r = ctx.client(ana).post(f"{T}{first['id']}/move/", {"column": done["id"], "index": 0}, format="json").json()
    assert r["completed_at"] and r["column"] == done["id"]
    r = ctx.client(ana).post(f"{T}{first['id']}/move/", {"column": doing["id"], "index": 5}, format="json").json()
    assert r["completed_at"] is None
    # Coluna com tarefa não sai; a última coluna também não.
    assert ctx.client().delete(f"{COL}{doing['id']}/").status_code == 422
    assert ctx.client().delete(f"{COL}{done['id']}/").status_code == 204
    # Marcar a coluna como "concluída" conclui o que está nela.
    ctx.client().patch(f"{COL}{doing['id']}/", {"is_done": True}, format="json")
    assert Task.all_objects.get(pk=first["id"]).completed_at is not None
    # Reordenar colunas.
    r = ctx.client().post(f"{B}{board['id']}/columns-order/", {"ids": [doing["id"], todo["id"]]}, format="json")
    assert [c["id"] for c in r.json()] == [doing["id"], todo["id"]]


def test_mover_muitas_vezes_no_mesmo_lugar_renumera(ctx):
    _on(ctx)
    board = _board(ctx)
    todo = _full(ctx, board)["columns"][0]
    ids = [ctx.client().post(T, {"column": todo["id"], "title": f"T{i}"}, format="json").json()["id"] for i in range(3)]
    for _ in range(60):  # sempre entre o 1º e o 2º: o espaço acaba e a coluna é renumerada
        ctx.client().post(f"{T}{ids[2]}/move/", {"column": todo["id"], "index": 1}, format="json")
        ctx.client().post(f"{T}{ids[1]}/move/", {"column": todo["id"], "index": 1}, format="json")
    order = [t["id"] for t in sorted(_full(ctx, board)["tasks"], key=lambda t: t["position"])]
    assert order[0] == ids[0] and set(order) == set(ids)


def test_comentarios_avisam_e_so_o_autor_apaga(ctx):
    _on(ctx)
    ana = ctx.user("ana", "seller")
    board = _board(ctx, members=[ana.pk])
    todo = _full(ctx, board)["columns"][0]
    task = ctx.client().post(T, {"column": todo["id"], "title": "Vitrine", "assignees": [ana.pk]}, format="json").json()
    r = ctx.client().post(f"{T}{task['id']}/comments/", {"text": "Fica pronta sexta?"}, format="json")
    assert r.status_code == 201 and r.json()[0]["mine"]
    assert any("comentou" in t for t in _notes(ana, "tasks"))
    comment = r.json()[0]["id"]
    assert ctx.client(ana).delete(f"{T}{task['id']}/comments/{comment}/").status_code == 403
    assert ctx.client().delete(f"{T}{task['id']}/comments/{comment}/").status_code == 204
    assert ctx.client().get(f"{T}{task['id']}/comments/").json() == []
    assert ctx.client().post(f"{T}{task['id']}/comments/", {"text": " "}, format="json").status_code == 422


# ── Agenda ───────────────────────────────────────────────────────────────────────────────────────────────────


def test_evento_so_para_quem_criou_e_quem_foi_marcado(ctx):
    ana, bia = ctx.user("ana", "seller"), ctx.user("bia", "seller")
    r = ctx.client().post(EV, {"title": "Reunião de metas", "category": "meeting", "start_at": "2026-12-10T09:00",
                               "end_at": "2026-12-10T10:00", "attendees": [ana.pk]}, format="json")
    assert r.status_code == 201, r.json()
    event = r.json()
    assert event["mine"] and event["color"] == "purple"
    assert "marcou você num evento" in _notes(ana, "agenda")[0]
    assert ctx.client(ana).get(f"{EV}{event['id']}/").status_code == 200
    assert ctx.client(bia).get(f"{EV}{event['id']}/").status_code == 404
    assert ctx.client(ana).patch(f"{EV}{event['id']}/", {"title": "x"}, format="json").status_code == 403
    assert ctx.client(ana).delete(f"{EV}{event['id']}/").status_code == 403
    r = ctx.client().patch(f"{EV}{event['id']}/", {"attendees": [ana.pk, bia.pk]}, format="json")
    assert r.status_code == 200 and len(_notes(ana, "agenda")) == 1 and len(_notes(bia, "agenda")) == 1
    r = ctx.client().post(EV, {"title": "X", "start_at": "2026-12-10T09:00", "end_at": "2026-12-10T08:00"}, format="json")
    assert r.status_code == 422 and "antes do início" in str(r.json())


def test_dia_inteiro_e_fim_padrao(ctx):
    r = ctx.client().post(EV, {"title": "Inventário", "category": "day_off", "all_day": True,
                               "start_at": "2026-12-24T15:00", "end_at": "2026-12-25T08:00"}, format="json").json()
    start, end = timezone.localtime(timezone.datetime.fromisoformat(r["start_at"])), \
        timezone.localtime(timezone.datetime.fromisoformat(r["end_at"]))
    assert (start.day, start.hour, end.day, end.hour, end.minute) == (24, 0, 25, 23, 59)
    r = ctx.client().post(EV, {"title": "Ligar fornecedor", "start_at": "2026-12-11T14:00"}, format="json").json()
    assert timezone.datetime.fromisoformat(r["end_at"]) - timezone.datetime.fromisoformat(r["start_at"]) == timedelta(hours=1)


def test_calendario_junta_eventos_prazos_e_ferias(ctx):
    _on(ctx)
    ana = ctx.user("ana", "seller")
    board = _board(ctx)
    todo = _full(ctx, board)["columns"][0]
    ctx.client().post(T, {"column": todo["id"], "title": "Entregar vitrine", "due_date": "2026-12-15", "due_time": "18:00"},
                      format="json")
    ctx.client().post(EV, {"title": "Exame periódico", "category": "hr", "start_at": "2026-12-16T08:00"}, format="json")
    emp = ctx.client().post("/api/v1/hr/employees/", {"name": "Carla Souza", "hire_date": "2024-01-08", "salary": "2000",
                                                      "contract_type": "clt"}, format="json").json()
    r = ctx.client().post("/api/v1/hr/vacations/", {"employee": emp["id"], "start_date": "2026-12-14", "days": 10},
                          format="json")
    assert r.status_code == 201, r.json()
    feed = ctx.client().get(FEED, {"start": "2026-12-01", "end": "2026-12-31"}).json()["items"]
    kinds = {i["kind"]: i for i in feed}
    assert set(kinds) == {"event", "task", "vacation"}
    assert kinds["task"]["start"] == "2026-12-15T18:00" and kinds["task"]["url"].startswith(f"/tarefas/{board['id']}")
    assert kinds["vacation"]["title"] == "Férias: Carla Souza"
    # Quem não é membro, não foi marcado e não vê o RH: nada.
    assert ctx.client(ana).get(FEED, {"start": "2026-12-01", "end": "2026-12-31"}).json()["items"] == []
    assert ctx.client().get(FEED, {"start": "2026-12-01", "end": "2027-12-31"}).status_code == 422
    assert ctx.client().get(FEED, {"start": "ontem", "end": "2026-12-31"}).status_code == 422


def test_evento_do_rh_com_funcionario_so_para_quem_ve_o_rh(ctx):
    _on(ctx)
    emp = ctx.client().post("/api/v1/hr/employees/", {"name": "Carla Souza", "hire_date": "2024-01-08",
                                                      "contract_type": "clt"}, format="json").json()
    seller = ctx.user("ana", "seller")
    r = ctx.client(seller).post(EV, {"title": "X", "start_at": "2026-12-16T08:00", "employee": emp["id"]}, format="json")
    assert r.status_code == 400
    r = ctx.client().post(EV, {"title": "Exame", "start_at": "2026-12-16T08:00", "employee": emp["id"]}, format="json")
    assert r.status_code == 201 and r.json()["employee_name"] == "Carla Souza"


def test_lembretes_de_evento_e_de_prazo(ctx):
    _on(ctx)
    ana = ctx.user("ana", "seller")
    soon = timezone.localtime() + timedelta(minutes=20)
    ctx.client().post(EV, {"title": "Visita do fornecedor", "start_at": soon.strftime("%Y-%m-%dT%H:%M"),
                           "attendees": [ana.pk], "remind_minutes": 30}, format="json")
    ctx.client().post(EV, {"title": "Depois", "start_at": (soon + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")},
                      format="json")
    assert agenda.reminders() == 2  # ana e quem criou
    assert agenda.reminders() == 0
    assert any(t.startswith("Lembrete: Visita") for t in _notes(ana, "agenda"))

    board = _board(ctx, members=[ana.pk])
    todo = _full(ctx, board)["columns"][0]
    tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
    task = ctx.client().post(T, {"column": todo["id"], "title": "Pagar aluguel", "due_date": tomorrow,
                                 "assignees": [ana.pk]}, format="json").json()
    assert boards.due_reminders() == 1 and boards.due_reminders() == 0
    assert "Tarefa vence amanhã" in _notes(ana, "tasks")
    ctx.client().patch(f"{T}{task['id']}/", {"due_date": timezone.localdate().isoformat()}, format="json")
    assert boards.due_reminders() == 1  # prazo novo, aviso novo


def test_prazo_sem_o_modulo_nao_avisa_ate_ele_voltar(ctx):
    """Plano sem Tarefas (trocou de plano): o aviso levaria para "sem acesso". Fica guardado até o módulo voltar."""
    _on(ctx)
    ana = ctx.user("ana", "seller")
    board = _board(ctx, members=[ana.pk])
    todo = _full(ctx, board)["columns"][0]
    ctx.client().post(T, {"column": todo["id"], "title": "Inventário", "assignees": [ana.pk],
                          "due_date": timezone.localdate().isoformat()}, format="json")
    ctx.account.extra_modules = []
    ctx.account.save()
    assert boards.due_reminders() == 0
    assert not any(t.startswith("Tarefa vence") for t in _notes(ana, "tasks"))
    _on(ctx)
    assert boards.due_reminders() == 1 and "Tarefa vence hoje" in _notes(ana, "tasks")


def test_pessoas_da_conta(ctx):
    ana = ctx.user("ana", "seller")
    create_account(name="Outra", admin_username="outra", admin_password="senha123")
    rows = ctx.client(ana).get("/api/v1/people/", {"search": "an"}).json()["results"]
    assert [r["name"] for r in rows] == ["Ana"]
    names = [r["name"] for r in ctx.client(ana).get("/api/v1/people/").json()["results"]]
    assert "Ana" in names and all(n != "outra" for n in names)


def test_so_o_dono_ou_quem_ele_deixou_gerencia_o_quadro_e_as_colunas(ctx):
    """Membro trabalha nos cartões; mudar o quadro e as colunas é do dono e de quem ele escolher (gestores).
    Só o dono escolhe quem entra e quem gerencia — nem o administrador da conta vê o quadro sem ser membro."""
    _on(ctx)
    ana, bia, caio = ctx.user("ana", "seller"), ctx.user("bia", "seller"), ctx.user("caio", "seller")
    board = _board(ctx, ana, members=[bia.pk, caio.pk])
    assert ctx.client().get(f"{B}{board['id']}/").status_code == 404  # administrador da conta, sem ser membro
    todo = _full(ctx, board, ana)["columns"][0]
    bia_api = ctx.client(bia)
    # Membro: cartão sim; quadro e colunas não.
    assert bia_api.post(T, {"column": todo["id"], "title": "Fotos"}, format="json").status_code == 201
    assert bia_api.patch(f"{B}{board['id']}/", {"name": "Meu"}, format="json").status_code == 403
    assert bia_api.patch(f"{COL}{todo['id']}/", {"color": "red"}, format="json").status_code == 403
    assert bia_api.post(COL, {"board": board["id"], "name": "Nova"}, format="json").status_code == 403
    assert bia_api.post(f"{B}{board['id']}/columns-order/", {"ids": [todo["id"]]}, format="json").status_code == 403
    # O dono deixa a Bia gerenciar (gestor precisa ser membro: quem não é fica de fora).
    owner = ctx.client(ana)
    r = owner.patch(f"{B}{board['id']}/", {"managers": [bia.pk, ctx.admin.pk]}, format="json")
    assert r.status_code == 200 and r.json()["managers"] == [bia.pk]
    assert bia_api.get(f"{B}{board['id']}/").json()["can_manage"] is True
    assert bia_api.patch(f"{COL}{todo['id']}/", {"color": "red"}, format="json").json()["color"] == "red"
    assert bia_api.post(COL, {"board": board["id"], "name": "Revisão", "color": "teal"}, format="json").status_code == 201
    # Gestor muda o quadro, mas não escolhe quem entra nem quem gerencia.
    assert bia_api.patch(f"{B}{board['id']}/", {"name": "Coleção de verão"}, format="json").status_code == 200
    r = bia_api.patch(f"{B}{board['id']}/", {"members": [ana.pk, bia.pk, caio.pk, ctx.admin.pk]}, format="json")
    assert r.status_code == 400 and "members" in r.json()["error"]["message"]
    assert bia_api.patch(f"{B}{board['id']}/", {"managers": [bia.pk, caio.pk]}, format="json").status_code == 400
    # Saiu do quadro: deixa de gerenciar.
    owner.patch(f"{B}{board['id']}/", {"members": [ana.pk, caio.pk]}, format="json")
    assert owner.get(f"{B}{board['id']}/").json()["managers"] == []


def test_superusuario_dono_do_quadro_pode_ser_responsavel(ctx):
    """O superusuário (suporte/admin) que criou o quadro é membro dele: pode se pôr como responsável. A regra geral
    de usuário da conta o recusaria; aqui vale a de membro do quadro."""
    _on(ctx)
    admin = ctx.user("admin2", "manager")
    admin.is_superuser = True
    admin.save()
    board = _board(ctx, admin)
    todo = _full(ctx, board, admin)["columns"][0]
    r = ctx.client(admin).post(T, {"column": todo["id"], "title": "Vitrine", "assignees": [admin.pk]}, format="json")
    assert r.status_code == 201, r.json()
    assert r.json()["assignees"] == [admin.pk]
    # Quem não é membro continua de fora, superusuário ou não.
    stranger = ctx.user("fora", "seller")
    r = ctx.client(admin).patch(f"{T}{r.json()['id']}/", {"assignees": [stranger.pk]}, format="json")
    assert r.status_code == 400 and "membro" in str(r.json())
