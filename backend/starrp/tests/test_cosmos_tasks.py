"""Tarefas da Cosmos em segundo plano (services/cosmos/work.py): plano em etapas, execução etapa a etapa, autonomia
(o que grava sozinho e o que pausa para aprovação), retomada, agenda, cartão na conversa e prestação de contas."""
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from starrp.models import (
    CosmosAction, CosmosConversation, CosmosMessage, CosmosTask, Notification, Product, UserProfile,
)
from starrp.services.cosmos import agent, bridge, tools, work

T = "/api/v1/cosmos/tasks/"


@pytest.fixture(autouse=True)
def _cosmos_module(ctx):
    ctx.account.extra_modules = ["cosmos"]
    ctx.account.save(update_fields=["extra_modules"])


class Model:
    """Modelo falso SEM streaming: cada chamada devolve a próxima resposta do roteiro (texto ou ferramenta)."""

    def __init__(self):
        self.script, self.requests = [], []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def say(self, text):
        self.script.append(("text", text))
        return self

    def call(self, name, **arguments):
        self.script.append(("tool", name, arguments))
        return self

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        kind = self.script.pop(0) if self.script else ("text", "Feito.")
        usage = SimpleNamespace(total_tokens=100, prompt_tokens=80, completion_tokens=20, prompt_tokens_details=None)
        if kind[0] == "text":
            message = SimpleNamespace(content=kind[1], tool_calls=None)
        else:
            call = SimpleNamespace(id=f"c{len(self.requests)}", function=SimpleNamespace(
                name=kind[1], arguments=json.dumps(kind[2])))
            message = SimpleNamespace(content="", tool_calls=[call])
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


@pytest.fixture
def model(monkeypatch, settings):
    settings.OPENAI_API_KEY = "sk-test"
    fake = Model()
    monkeypatch.setattr(agent, "_client", lambda account=None: fake)
    return fake


def _chat(ctx, user=None):
    actor = bridge.actor_for(user or ctx.admin, str(ctx.store.pk))
    conversation = CosmosConversation.all_objects.create(account=ctx.account, user=actor.user, title="Teste")
    return tools.ToolContext(actor=actor, conversation=conversation)


def _create(chat, **spec):
    body = {"titulo": "Revisar produtos", "objetivo": "Achar produtos sem descrição.",
            "etapas": [{"titulo": "Levantar", "instrucao": "Liste os produtos."},
                       {"titulo": "Relatar", "instrucao": "Resuma."}], **spec}
    out = tools.run(chat, "criar_tarefa", body)
    return out, CosmosTask.all_objects.filter(conversation=chat.conversation).order_by("-created_at").first()


def test_tarefa_roda_as_etapas_e_presta_contas_na_conversa(ctx, model):
    model.say("Achei 3 produtos sem descrição: A, B e C.").say("Resumo: 3 produtos para completar.")
    chat = _chat(ctx)
    out, task = _create(chat)
    assert "criada" in out and chat.blocks == [{"type": "task", "task": {"id": str(task.pk), "title": "Revisar produtos"}}]
    task.refresh_from_db()
    assert task.status == CosmosTask.Status.DONE
    run = task.current_run
    assert [s.status for s in run.steps.order_by("position")] == ["done", "done"] and run.tokens == 200
    assert "Achei 3 produtos" in run.report and "Etapas" in run.report
    # A 2ª etapa recebeu o que a 1ª achou; nada de botões nem tarefa dentro de tarefa.
    second = model.requests[1]["messages"][1]["content"]
    assert "Achei 3 produtos" in second and "etapa 2 de 2" in second
    names = {d["function"]["name"] for d in model.requests[0]["tools"]}
    assert not names & {"mostrar_botoes", "criar_tarefa", "propor_alteracao"}  # analisar: nem propõe
    # Prestação de contas: mensagem na conversa com o cartão (sem link) e aviso no sino, sem URL.
    last = CosmosMessage.all_objects.filter(conversation=chat.conversation).order_by("-position").first()
    assert "Terminei a tarefa" in last.content and last.blocks[0]["type"] == "task"
    note = Notification.all_objects.get(recipient=ctx.admin, entity="cosmostask")
    assert note.url == "" and "concluída" in note.title
    assert [e.kind for e in task.events.order_by("created_at")][:3] == ["created", "run", "step"]


def test_autonomia_segura_grava_sozinha_o_que_e_seguro(ctx, model):
    variant = ctx.product("Camiseta", price="50.00", sku="CAM")
    path = f"/catalog/products/{variant.product_id}/"
    model.call("propor_alteracao", metodo="PATCH", caminho=path, titulo="Descrição da camiseta",
               corpo={"description": "<p>Camiseta de algodão.</p>"}).say("Completei a descrição.")
    _out, task = _create(_chat(ctx), autonomia="safe", etapas=[{"titulo": "Completar", "instrucao": "Descreva."}])
    task.refresh_from_db()
    assert task.status == CosmosTask.Status.DONE
    action = CosmosAction.all_objects.get(task=task)
    assert action.auto and action.status == CosmosAction.Status.EXECUTED
    assert "algodão" in Product.all_objects.get(pk=variant.product_id).description
    assert task.current_run.changes == 1 and "1 automáticas" in task.current_run.report


def test_o_que_nao_e_seguro_pausa_e_o_dono_aprova_pelo_cartao(ctx, model):
    variant = ctx.product("Bermuda", price="80.00", sku="BER")
    path = f"/catalog/products/{variant.product_id}/"
    model.call("propor_alteracao", metodo="DELETE", caminho=path, titulo="Excluir bermuda").say("Propus excluir.") \
        .say("Relatório: 1 exclusão aprovada.")
    chat = _chat(ctx)
    _out, task = _create(chat, autonomia="supervised")
    task.refresh_from_db()
    assert task.status == CosmosTask.Status.WAITING  # exclusão SEMPRE pede aprovação
    assert Product.all_objects.get(pk=variant.product_id).deleted_at is None
    card = ctx.client().get(f"{T}{task.pk}/").json()
    assert card["status"] == "waiting" and card["pending_count"] == 1 and card["can_manage"]
    assert Notification.all_objects.filter(recipient=ctx.admin, title__contains="aguardando").exists()

    r = ctx.client().post(f"{T}{task.pk}/decide/", {"actions": [card["pending"][0]["id"]], "approve": True}, format="json")
    assert r.status_code == 200, r.json()
    task.refresh_from_db()
    assert task.status == CosmosTask.Status.DONE  # retomou sozinha e terminou
    assert Product.all_objects.get(pk=variant.product_id).deleted_at is not None
    assert "1 aprovadas" in task.current_run.report


def test_gravar_exige_poder_propor_e_so_o_dono_ve_sem_a_central(ctx, model):
    seller = ctx.user("vendedora", "seller")
    profile = UserProfile.all_objects.get(user=seller)
    profile.cosmos_enabled = True
    profile.save()
    from starrp.models import Permission

    profile.extra_permissions.add(Permission.objects.get(code="cosmos.access"))
    out, _task = _create(_chat(ctx, seller), autonomia="safe")
    assert "permissão" in out
    model.say("ok").say("ok")
    _out, mine = _create(_chat(ctx, seller))
    assert ctx.client(seller).get(f"{T}{mine.pk}/").status_code == 200
    admin_task = _create(_chat(ctx))[1]
    assert ctx.client(seller).get(f"{T}{admin_task.pk}/").status_code == 404  # sem a central: só as próprias
    assert ctx.client(seller).post(f"{T}{admin_task.pk}/cancel/").status_code == 404
    assert ctx.client().get(T).json()["count"] == 2  # admin (central): as da equipe toda


def test_agenda_semanal_e_mensal_e_o_relogio_dispara(ctx, model):
    chat = _chat(ctx)
    _out, task = _create(chat, agenda="weekly", dia_da_semana=0, horario="07:30")
    assert task.status == CosmosTask.Status.PLANNED and task.next_run_at is not None
    local = timezone.localtime(task.next_run_at)
    assert local.weekday() == 0 and (local.hour, local.minute) == (7, 30)
    monthly = CosmosTask(schedule="monthly", schedule_day=31, schedule_time=task.schedule_time)
    nxt = work.next_run(monthly, timezone.make_aware(timezone.datetime(2027, 2, 10, 12, 0)))
    assert (nxt.month, nxt.day) == (2, 28)  # 31 = último dia do mês

    model.say("Rodou.").say("Fim.")
    work.tick(task.next_run_at + timedelta(minutes=1))
    task.refresh_from_db()
    assert task.status == CosmosTask.Status.PLANNED and task.runs_count == 1  # rodou e voltou a esperar a próxima
    assert task.current_run.status == "done" and task.next_run_at > timezone.now()


def test_worker_caiu_no_meio_o_relogio_retoma(ctx, model, settings):
    settings.COSMOS_TASKS_SYNC = False
    from starrp.services.cosmos import work as w

    calls = []
    monkey = pytest.MonkeyPatch()
    monkey.setattr(w, "enqueue", lambda task_id, countdown=0: calls.append(task_id))
    try:
        _out, task = _create(_chat(ctx))
    finally:
        monkey.undo()
    settings.COSMOS_TASKS_SYNC = True
    CosmosTask.all_objects.filter(pk=task.pk).update(status="running", heartbeat_at=timezone.now() - timedelta(minutes=30))
    model.say("Etapa 1.").say("Etapa 2.")
    assert work.tick()["resumed"] == 1
    task.refresh_from_db()
    assert task.status == CosmosTask.Status.DONE and task.events.filter(kind="recovered").exists()


def test_etapa_que_falha_tenta_tres_vezes_e_avisa(ctx, model, monkeypatch):
    monkeypatch.setattr(work, "RETRY_SECONDS", 0)
    from openai import APIError

    def boom(**kwargs):
        raise APIError("fora do ar", request=SimpleNamespace(), body=None)

    model.chat.completions.create = boom
    _out, task = _create(_chat(ctx))
    task.refresh_from_db()
    assert task.status == CosmosTask.Status.FAILED and "3 vezes" in task.last_error
    assert task.current_run.steps.first().attempts == 3
    assert Notification.all_objects.filter(recipient=ctx.admin, title__contains="falha").exists()


def test_cancelar_pausar_e_limite_de_tarefas(ctx, model, monkeypatch):
    chat = _chat(ctx)
    _out, task = _create(chat, agenda="daily")
    api = ctx.client()
    assert api.post(f"{T}{task.pk}/pause/").json()["status"] == "paused"
    assert api.post(f"{T}{task.pk}/resume/").json()["status"] == "planned"
    assert api.post(f"{T}{task.pk}/cancel/").json()["status"] == "cancelled"
    monkeypatch.setattr(work, "MAX_ACTIVE", 1)
    _create(chat, agenda="daily")
    out, _ = _create(chat, agenda="daily")
    assert "já tem 1 tarefas" in out
    assert api.post(T, {"title": "x"}, format="json").status_code == 400  # só nasce pela conversa
