"""Ordens de serviço: entrada → bancada → orçamento (link do Orçamento ou balcão) → saída (entrega com peças e conta a
receber, ou sem conserto aguardando retirada e descarte com autorização)."""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from starrp.models import (
    Customer, FinancialTitle, InstallmentCharge, Notification, Proposal, ServiceOrder, StockMovement,
    UserProfile,
)
from starrp.services import catalog

OS = "/api/v1/service-orders/"
PUB = "/api/v1/public/proposals/"


def _modules(ctx, *extra):
    ctx.account.extra_modules = ["service_orders", *extra]
    ctx.account.save()


def _customer(ctx):
    with ctx.tenant():
        return Customer.objects.create(account=ctx.account, name="Maria Souza", phone="(21) 98888-0000", created_by=ctx.admin)


def _labor(ctx):
    return catalog.create_simple(ctx.account.id, ctx.admin, name="Mão de obra - reparo", sku="MO1", price=Decimal("120.00"),
                                 barcodes=[], type="service")


def _create(ctx, api=None, **extra):
    api = api or ctx.client()
    customer = _customer(ctx)
    body = {"customer": str(customer.pk), "item": "Notebook", "brand": "Dell", "model_name": "Inspiron 15",
            "serial": "SN-9988", "reported_problem": "Não liga", "accessories": ["Carregador", "Mochila"],
            "condition": "Risco na tampa", **extra}
    r = api.post(OS, body, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def _quote(ctx, api, order_id, part_qty="1"):
    from starrp.services import stock

    part = ctx.product("Tela 15,6", price="450.00", sku="TELA")
    stock.move(part, stock.default_warehouse(ctx.store), Decimal("5"), StockMovement.Kind.PURCHASE)
    labor = _labor(ctx)
    r = api.patch(f"{OS}{order_id}/", {"diagnosis": "Tela queimada; troca da tela.", "items": [
        {"variant": str(part.pk), "quantity": part_qty}, {"variant": str(labor.pk), "quantity": "1"}]}, format="json")
    assert r.status_code == 200, r.json()
    return part, labor


def test_entrada_registra_quem_recebeu_numero_e_historico(ctx):
    _modules(ctx)
    data = _create(ctx)
    assert data["number"] == 1 and data["status"] == "received" and data["received_by_name"]
    assert data["accessories"] == ["Carregador", "Mochila"]
    assert "Carregador, Mochila" in data["entries"][0]["text"] and data["entries"][0]["kind"] == "status"


def test_bancada_registra_o_historico_e_a_busca_acha_pelo_que_foi_escrito(ctx):
    _modules(ctx)
    api = ctx.client()
    data = _create(ctx, api)
    r = api.post(f"{OS}{data['id']}/entries/", {"kind": "test", "text": "Fonte ok; placa-mãe com curto no capacitor C45."},
                 format="json")
    assert r.status_code == 201, r.json()
    assert r.json()["status"] == "bench"  # o técnico começou: está na bancada
    assert [e["kind"] for e in r.json()["entries"]] == ["status", "test"]
    found = api.get(OS, {"search": "capacitor C45"}).json()
    assert found["count"] == 1 and found["results"][0]["id"] == data["id"]
    assert api.get(OS, {"search": "SN-9988"}).json()["count"] == 1
    # Histórico não se forja: "andamento" é só do sistema.
    assert api.post(f"{OS}{data['id']}/entries/", {"kind": "status", "text": "x"}, format="json").status_code == 400


def test_orcamento_pelo_link_aceito_libera_execucao_e_entrega_baixa_pecas_sem_cobrar_duas_vezes(ctx):
    _modules(ctx, "proposals", "finance", "stock")
    api = ctx.client()
    data = _create(ctx, api)
    part, _labor_variant = _quote(ctx, api, data["id"])
    # Sem diagnóstico/itens não orça; com eles, nasce o Orçamento com o link.
    sent = api.post(f"{OS}{data['id']}/send-quote/", {"password": "TELA2026"}, format="json")
    assert sent.status_code == 200, sent.json()
    order = ServiceOrder.all_objects.get(pk=data["id"])
    assert order.status == "waiting" and order.proposal.title.startswith("OS 1")
    assert api.patch(f"{OS}{data['id']}/", {"item": "Outro"}, format="json").status_code == 409  # orçada: trava

    token = sent.json()["url"].rsplit("/", 1)[1]
    anon = type(api)()
    view = anon.post(f"{PUB}{token}/", {"action": "open", "password": "TELA2026"}, format="json").json()
    assert view["intro"] == "Tela queimada; troca da tela." and view["options"][0]["once_total"] == "570.00"
    ok = anon.post(f"{PUB}{token}/", {"action": "accept", "access": view["access"], "option": view["options"][0]["id"],
                                      "name": "Maria Souza"}, format="json")
    assert ok.status_code == 200, ok.json()
    order.refresh_from_db()
    assert order.status == "approved" and order.approved_channel == "Link" and order.billed_at
    assert Notification.all_objects.filter(entity="serviceorder", title__contains="aprovada").exists()

    assert api.post(f"{OS}{data['id']}/finish/", {}, format="json").json()["status"] == "ready"
    r = api.post(f"{OS}{data['id']}/deliver/", {"to": "Maria Souza", "document": "123.456.789-09"}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["status"] == "delivered" and r.json()["delivered_document"] == "12345678909"
    # A peça saiu do estoque (o serviço não estoca); a conta a receber veio só do aceite (uma).
    moves = StockMovement.all_objects.filter(source_key__startswith="service_order_item:")
    assert [(m.variant_id, m.quantity) for m in moves] == [(part.pk, Decimal("-1.000"))]
    titles = FinancialTitle.all_objects.filter(customer__name="Maria Souza")
    assert titles.count() == 1 and titles.get().total == Decimal("570.00")
    assert not InstallmentCharge.all_objects.exists()  # nada de boleto
    assert len(r.json()["titles"]) == 1


def test_aprovado_no_balcao_gera_a_conta_na_entrega(ctx):
    _modules(ctx, "finance")
    api = ctx.client()
    data = _create(ctx, api)
    _quote(ctx, api, data["id"], part_qty="2")
    assert api.post(f"{OS}{data['id']}/approve/", {"name": "ab"}, format="json").status_code == 422
    r = api.post(f"{OS}{data['id']}/approve/", {"name": "Maria Souza", "channel": "Telefone"}, format="json")
    assert r.status_code == 200 and r.json()["status"] == "approved", r.json()
    api.post(f"{OS}{data['id']}/finish/", {}, format="json")
    api.post(f"{OS}{data['id']}/deliver/", {"to": "João (marido)"}, format="json")
    title = FinancialTitle.all_objects.get(service_order_id=data["id"])
    assert title.kind == "receivable" and title.total == Decimal("1020.00") and title.customer.name == "Maria Souza"
    # Entregar de novo não existe.
    assert api.post(f"{OS}{data['id']}/deliver/", {"to": "Maria"}, format="json").status_code == 409


def test_sem_conserto_aguarda_e_descarte_so_depois_do_prazo_com_autorizacao(ctx):
    _modules(ctx)
    api = ctx.client()
    data = _create(ctx, api, pickup_days=30)
    assert api.post(f"{OS}{data['id']}/close/", {"outcome": "no_repair", "reason": ""}, format="json").status_code == 422
    r = api.post(f"{OS}{data['id']}/close/", {"outcome": "no_repair", "reason": "Placa sem peça de reposição"}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["status"] == "pickup" and r.json()["pickup_deadline"] == str(timezone.localdate() + timedelta(days=30))
    early = api.post(f"{OS}{data['id']}/discard/", {"reason": "Lixo eletrônico",
                                                   "approval": {"username": "admin", "password": "x"}}, format="json")
    assert early.status_code == 409 and early.json()["error"]["code"] == "service_order_in_deadline"

    ServiceOrder.all_objects.filter(pk=data["id"]).update(pickup_deadline=timezone.localdate() - timedelta(days=1))
    assert api.get(OS, {"overdue": "1"}).json()["count"] == 1
    # Técnico (sem a permissão) e sem autorização: barrado; senha errada: barrado.
    tech = ctx.user("tecnico", "technician")
    no_auth = ctx.client(tech).post(f"{OS}{data['id']}/discard/", {"reason": "Lixo eletrônico"}, format="json")
    assert no_auth.status_code == 403 and no_auth.json()["error"]["code"] == "approval_required"
    ctx.admin.set_password("senha-forte-1")
    ctx.admin.save()
    wrong = ctx.client(tech).post(f"{OS}{data['id']}/discard/", {"reason": "Lixo eletrônico", "approval": {
        "username": ctx.admin.username, "password": "errada"}}, format="json")
    assert wrong.status_code == 403
    ok = ctx.client(tech).post(f"{OS}{data['id']}/discard/", {"reason": "Lixo eletrônico (coleta certificada)", "approval": {
        "username": ctx.admin.username, "password": "senha-forte-1"}}, format="json")
    assert ok.status_code == 200, ok.json()
    assert ok.json()["status"] == "discarded" and ok.json()["discard_authorized_by_name"]
    assert "autorizado por" in ok.json()["entries"][-1]["text"]


def test_recusado_no_link_vai_para_retirada_sem_cobrar(ctx):
    _modules(ctx, "proposals", "finance", "stock")
    api = ctx.client()
    data = _create(ctx, api)
    _quote(ctx, api, data["id"])
    sent = api.post(f"{OS}{data['id']}/send-quote/", {}, format="json").json()
    token = sent["url"].rsplit("/", 1)[1]
    anon = type(api)()
    view = anon.post(f"{PUB}{token}/", {"action": "open", "password": sent["password"]}, format="json").json()
    anon.post(f"{PUB}{token}/", {"action": "decline", "access": view["access"], "reason": "Caro"}, format="json")
    order = ServiceOrder.all_objects.get(pk=data["id"])
    assert order.status == "pickup" and order.outcome == "declined" and order.pickup_deadline
    r = api.post(f"{OS}{data['id']}/deliver/", {"to": "Maria Souza"}, format="json")
    assert r.status_code == 200 and r.json()["status"] == "delivered"
    assert not StockMovement.all_objects.filter(source_key__startswith="service_order_item:").exists()
    assert not FinancialTitle.all_objects.exists()


def test_revisar_derruba_o_link_e_aprovar_no_balcao_cancela_o_orcamento_aberto(ctx):
    _modules(ctx, "proposals")
    api = ctx.client()
    data = _create(ctx, api)
    _quote(ctx, api, data["id"])
    api.post(f"{OS}{data['id']}/send-quote/", {}, format="json")
    first = ServiceOrder.all_objects.get(pk=data["id"]).proposal
    assert api.post(f"{OS}{data['id']}/revise/", {}, format="json").json()["status"] == "bench"
    first.refresh_from_db()
    assert first.status == "cancelled"
    api.post(f"{OS}{data['id']}/send-quote/", {}, format="json")
    second = ServiceOrder.all_objects.get(pk=data["id"]).proposal
    assert second.pk != first.pk
    api.post(f"{OS}{data['id']}/approve/", {"name": "Maria Souza"}, format="json")
    second.refresh_from_db()
    assert second.status == "cancelled" and Proposal.all_objects.filter(status="cancelled").count() == 2


def test_sem_modulo_de_orcamentos_pede_aprovacao_no_balcao_e_modulo_desligado_fecha(ctx):
    _modules(ctx)
    api = ctx.client()
    data = _create(ctx, api)
    _quote(ctx, api, data["id"])
    r = api.post(f"{OS}{data['id']}/send-quote/", {}, format="json")
    assert r.status_code == 422 and r.json()["error"]["code"] == "service_order_no_proposals"
    ctx.account.extra_modules = []
    ctx.account.save()
    assert api.get(OS).status_code == 403


def test_tecnico_so_os_vinculados_e_vendedor_sem_acesso(ctx):
    _modules(ctx)
    tech = ctx.user("tecnico2", "technician")
    profile = UserProfile.all_objects.get(user=tech)
    from starrp.models import Permission

    profile.extra_permissions.add(Permission.objects.get(code="service_orders.own_only"))
    mine = _create(ctx, ctx.client(), assignee=tech.pk)
    other = _create(ctx, ctx.client())
    api = ctx.client(tech)
    assert [row["id"] for row in api.get(OS).json()["results"]] == [mine["id"]]
    assert api.get(f"{OS}{other['id']}/").status_code == 404
    seller = ctx.user("vend", "seller")
    assert ctx.client(seller).get(OS).status_code == 403


def test_outra_conta_nao_ve(ctx, other):
    _modules(ctx)
    data = _create(ctx)
    other.account.extra_modules = ["service_orders"]
    other.account.save()
    assert other.client().get(f"{OS}{data['id']}/").status_code == 404


R = "/api/v1/reports/book/"


def _done_order(ctx, api, name, outcome="repaired"):
    data = _create(ctx, api)
    if outcome == "repaired":
        _quote(ctx, api, data["id"])
        api.post(f"{OS}{data['id']}/approve/", {"name": name}, format="json")
        api.post(f"{OS}{data['id']}/finish/", {}, format="json")
        api.post(f"{OS}{data['id']}/deliver/", {"to": name}, format="json")
    else:
        api.post(f"{OS}{data['id']}/close/", {"outcome": outcome, "reason": "Sem peça"}, format="json")
    return data


def test_relatorios_de_os_batem_com_as_ordens(ctx):
    _modules(ctx, "stock")
    api = ctx.client()
    done = _done_order(ctx, api, "Maria Souza")
    ServiceOrder.all_objects.filter(pk=done["id"]).update(assignee=ctx.admin)
    _done_order(ctx, api, "Maria Souza", outcome="no_repair")
    _create(ctx, api)  # ainda na fila

    body = api.get(f"{R}ordens-de-servico/").json()
    kpis = {k["label"]: k["value"] for k in body["kpis"]}
    assert kpis["Entradas"] == 3 and kpis["Concluídas"] == 2 and Decimal(kpis["Com conserto"]) == Decimal("50.0")
    assert Decimal(kpis["Faturado"]) == Decimal("570.00") and kpis["Em aberto agora"] == 1
    queue = body["blocks"][-1]
    assert queue["type"] == "table" and len(queue["rows"]) == 1

    techs = api.get(f"{R}tecnicos/").json()
    table = techs["blocks"][-1]["rows"]
    mine = next(r for r in table if r["tech"] != "Sem técnico")
    assert mine["repaired"] == 1 and Decimal(mine["value"]) == Decimal("570.00")

    pickups = api.get(f"{R}retiradas/").json()
    waiting = {k["label"]: k["value"] for k in pickups["kpis"]}
    assert waiting["Aguardando retirada"] == 1 and waiting["Retiradas no período"] == 1
    assert pickups["blocks"][0]["rows"][0]["outcome"] == "Sem conserto"


def test_relatorio_de_os_exige_ver_os_e_ver_relatorios(ctx):
    _modules(ctx)
    tech = ctx.user("tecnico3", "technician")  # vê as OS, não vê relatórios
    assert ctx.client(tech).get(f"{R}ordens-de-servico/").status_code == 403
    lead = ctx.user("coord", "service_lead")
    assert ctx.client(lead).get(f"{R}ordens-de-servico/").status_code == 200
    ctx.account.extra_modules = []
    ctx.account.save()
    assert ctx.client().get(f"{R}ordens-de-servico/").status_code == 403  # sem o módulo


def test_cliente_no_balcao_aprova_na_hora_sem_diagnostico_escrito_e_retira_em_sequencia(ctx):
    _modules(ctx, "proposals")
    api = ctx.client()
    data = _create(ctx, api)
    labor = _labor(ctx)
    api.patch(f"{OS}{data['id']}/", {"items": [{"variant": str(labor.pk), "quantity": "1"}]}, format="json")
    # Pelo link o cliente lê o diagnóstico: sem ele, não manda.
    link = api.post(f"{OS}{data['id']}/send-quote/", {}, format="json")
    assert link.status_code == 422 and link.json()["error"]["code"] == "service_order_diagnosis"
    # No balcão, aprova direto da entrada (o cliente ouviu do técnico).
    r = api.post(f"{OS}{data['id']}/approve/", {"name": "Maria Souza", "channel": "Balcão"}, format="json")
    assert r.status_code == 200 and r.json()["status"] == "approved", r.json()
    api.post(f"{OS}{data['id']}/finish/", {}, format="json")
    done = api.post(f"{OS}{data['id']}/deliver/", {"to": "Maria Souza"}, format="json").json()
    assert done["status"] == "delivered"
    kinds = [e["text"].split(" ")[0] for e in done["entries"]]
    assert kinds[0] == "Entrada:" and any("aprovado" in e["text"] for e in done["entries"])
    assert any("pronto" in e["text"] for e in done["entries"]) and done["entries"][-1]["text"].startswith("Retirado por")


# ── Aberta pela venda ─────────────────────────────────────────────────────────

def _install(ctx, opens=True):
    from starrp.models import Product

    service = ctx.product(name="Instalação", price="150.00", type=Product.Type.SERVICE, track_stock=False,
                          sku=f"INST-{int(opens)}")
    Product.all_objects.filter(pk=service.product_id).update(creates_service_order=opens)
    return service


def _sell(ctx, api, lines, **sale_fields):
    sale = api.post("/api/v1/sales/", sale_fields, format="json").json()
    for line in lines:
        api.post(f"/api/v1/sales/{sale['id']}/items/", line, format="json")
    total = api.get(f"/api/v1/sales/{sale['id']}/").json()["total"]
    return api.post(f"/api/v1/sales/{sale['id']}/checkout/",
                    {"payments": [{"method": str(ctx.methods["pix"].pk), "amount": total, "nsu": "1"}]}, format="json")


def test_servico_marcado_abre_a_os_paga_ligada_a_venda_e_ao_produto(ctx):
    from starrp.models import Category

    _modules(ctx)
    api = ctx.client()
    cat = Category.all_objects.create(account=ctx.account, name="Climatização")
    split = ctx.product(name="Ar Split 12000", price="2000.00", track_stock=False, category=cat)
    install = _install(ctx)
    api.post("/api/v1/catalog/service-rules/", {"service": str(install.product_id), "kind": "category",
                                                "categories": [str(cat.pk)]}, format="json")
    customer = _customer(ctx)

    r = _sell(ctx, api, [{"variant": str(split.pk), "services": [str(install.pk)]}], customer=str(customer.pk))

    assert r.status_code == 200, r.json()
    order = ServiceOrder.all_objects.get(sale_id=r.json()["id"])
    assert order.status == "approved" and order.item == "Ar Split 12000" and order.customer == customer
    assert order.approved_channel == f"Venda {r.json()['number']}" and order.number
    detail = api.get(f"{OS}{order.pk}/").json()
    assert detail["sale_info"]["number"] == r.json()["number"]
    assert detail["items"][0]["from_sale"] and detail["items"][0]["unit_price"] == "150.00"
    # Pronto e retirado: a venda já pagou — nada de conta a receber nem baixa de novo.
    api.post(f"{OS}{order.pk}/finish/", {}, format="json")
    api.post(f"{OS}{order.pk}/deliver/", {"to": "Maria Souza"}, format="json")
    order.refresh_from_db()
    assert order.status == "delivered" and not FinancialTitle.all_objects.filter(service_order=order).exists()


def test_sem_a_opcao_ou_sem_o_modulo_nao_abre_os(ctx):
    api = ctx.client()
    customer = _customer(ctx)
    plain = _install(ctx, opens=False)
    marked = _install(ctx)
    _sell(ctx, api, [{"variant": str(plain.pk)}], customer=str(customer.pk))
    _sell(ctx, api, [{"variant": str(marked.pk)}], customer=str(customer.pk))  # sem o módulo

    assert not ServiceOrder.all_objects.exists()


def test_venda_que_abre_os_pede_o_cliente_ou_usa_o_nome_digitado(ctx):
    _modules(ctx)
    api = ctx.client()
    install = _install(ctx)

    blocked = _sell(ctx, api, [{"variant": str(install.pk)}])
    named = _sell(ctx, api, [{"variant": str(install.pk)}], customer_name="João Avulso")

    assert blocked.status_code == 422 and blocked.json()["error"]["code"] == "service_order_customer"
    assert named.status_code == 200, named.json()
    assert ServiceOrder.all_objects.get(sale_id=named.json()["id"]).customer.name == "João Avulso"


def test_cancelar_a_venda_cancela_a_os(ctx):
    _modules(ctx)
    api = ctx.client()
    sale = _sell(ctx, api, [{"variant": str(_install(ctx).pk)}], customer=str(_customer(ctx).pk)).json()

    r = api.post(f"/api/v1/sales/{sale['id']}/cancel/", {"reason": "Cliente desistiu"}, format="json")

    assert r.status_code == 200, r.json()
    order = ServiceOrder.all_objects.get(sale_id=sale["id"])
    assert order.status == "cancelled"
    assert any("venda" in e.text and "Cliente desistiu" in e.text for e in order.entries.all())


def test_devolver_o_servico_inteiro_cancela_a_os_e_parte_so_registra(ctx):
    _modules(ctx)
    api = ctx.client()
    sale = _sell(ctx, api, [{"variant": str(_install(ctx).pk), "quantity": "2"}], customer=str(_customer(ctx).pk)).json()
    item = sale["items"][0]["id"]
    order = ServiceOrder.all_objects.get(sale_id=sale["id"])

    def give_back(qty):
        created = api.post(f"/api/v1/sales/{sale['id']}/returns/", {"items": [{"sale_item": item, "quantity": qty}],
                                                                     "reason": "Não precisou"}, format="json").json()
        assert api.post(f"/api/v1/returns/{created['id']}/complete/", {}, format="json").status_code == 200

    give_back("1")
    order.refresh_from_db()
    assert order.status == "approved" and any("1 de 2" in e.text for e in order.entries.all())
    give_back("1")
    order.refresh_from_db()
    assert order.status == "cancelled"
