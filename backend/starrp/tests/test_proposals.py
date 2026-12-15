"""Orçamentos com planos: montar com itens do catálogo, enviar por link com senha, o cliente personalizar e aceitar,
e o aceite gerar o financeiro (conta a receber do que é cobrado uma vez + recorrente do mensal, sem boleto)."""
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from starrp.models import Customer, FinancialTitle, Notification, Proposal, RecurringTitle
from starrp.services import catalog

P = "/api/v1/proposals/"
PUB = "/api/v1/public/proposals/"


def _service(ctx, name, price, sku):
    return catalog.create_simple(ctx.account.id, ctx.admin, name=name, sku=sku, price=Decimal(price),
                                 barcodes=[], type="service")


def _setup(ctx, tag=""):
    with ctx.tenant():
        customer = Customer.objects.create(account=ctx.account, name="Padaria Pão Quente", phone="(21) 99999-0000",
                                           created_by=ctx.admin)
    pdv = _service(ctx, "Plano PDV", "149.90", f"PDV{tag}")
    printer = ctx.product("Impressora térmica", price="890.00", sku=f"IMP{tag}")
    drawer = ctx.product("Gaveta de dinheiro", price="320.00", sku=f"GAV{tag}")
    return customer, pdv, printer, drawer


def _body(customer, pdv, printer, drawer):
    return {"title": "Sistema para a padaria", "customer": str(customer.pk), "intro": "Conforme conversamos.",
            "options": [
                {"name": "PDV + equipamentos", "is_recommended": True, "items": [
                    {"variant": str(pdv.pk), "quantity": "1", "billing": "monthly"},
                    {"variant": str(printer.pk), "quantity": "1", "quantity_editable": True, "max_quantity": "3"},
                    {"variant": str(drawer.pk), "quantity": "1", "optional": True, "selected": True},
                ]},
                {"name": "Só o PDV", "items": [{"variant": str(pdv.pk), "quantity": "1", "billing": "monthly"}]},
            ]}


def _module(ctx, *modules):
    ctx.account.extra_modules = ["proposals", *modules]
    ctx.account.save()


def _create(ctx, api=None, tag=""):
    if "proposals" not in (ctx.account.extra_modules or []):
        _module(ctx)
    api = api or ctx.client()
    customer, pdv, printer, drawer = _setup(ctx, tag)
    r = api.post(P, _body(customer, pdv, printer, drawer), format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def _open(proposal_id, api, password=None):
    sent = api.post(f"{P}{proposal_id}/send/", {}, format="json").json()
    token = sent["url"].rsplit("/", 1)[1]
    anon = type(api)()
    opened = anon.post(f"{PUB}{token}/", {"action": "open", "password": password or sent["password"]}, format="json")
    return sent, token, anon, opened


def test_monta_com_precos_do_catalogo_e_totais_por_opcao(ctx):
    data = _create(ctx)
    assert data["number"] == 1 and data["status"] == "draft"
    first, second = data["options"]
    assert [i["unit_price"] for i in first["items"]] == ["149.90", "890.00", "320.00"]
    assert first["once_total"] == "1210.00" and first["monthly_total"] == "149.90"
    assert second["once_total"] == "0.00" and second["monthly_total"] == "149.90"
    # A lista mostra os totais da opção recomendada.
    row = ctx.client().get(P).json()["results"][0]
    assert row["once_total"] == "1210.00" and "options" not in row


def test_envia_link_com_senha_e_cliente_abre_so_com_a_senha(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    sent, token, anon, opened = _open(data["id"], api, password="ERRADA12")
    assert len(sent["password"]) == 8 and sent["password"] in sent["text"] and sent["url"] in sent["text"]
    assert sent["phone"] == "21999990000"
    proposal = Proposal.all_objects.get(pk=data["id"])
    assert proposal.status == "sent" and sent["password"] not in proposal.password_hash

    head = anon.get(f"{PUB}{token}/").json()
    assert head["number"] == 1 and "options" not in head and "customer" not in head
    assert opened.status_code == 422 and opened.json()["error"]["code"] == "wrong_password"

    ok = anon.post(f"{PUB}{token}/", {"action": "open", "password": sent["password"].lower()}, format="json")
    assert ok.status_code == 200, ok.json()
    body = ok.json()
    assert body["access"] and len(body["options"]) == 2 and body["customer"] == "Padaria Q."
    proposal.refresh_from_db()
    assert proposal.status == "viewed" and proposal.viewed_at
    assert Notification.all_objects.filter(entity="proposal", object_id=str(proposal.pk), title__contains="abriu").exists()
    # O acesso assinado relê sem a senha.
    again = anon.post(f"{PUB}{token}/", {"action": "view", "access": body["access"]}, format="json")
    assert again.status_code == 200 and again.json()["title"] == "Sistema para a padaria"


def test_senha_errada_demais_bloqueia(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    _sent, token, anon, _ = _open(data["id"], api, password="XXXXXXXX")
    codes = [anon.post(f"{PUB}{token}/", {"action": "open", "password": "XXXXXXXX"}, format="json").status_code
             for _ in range(6)]
    assert codes[-1] == 429


def test_cliente_personaliza_e_aceita_com_valores_do_servidor(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    _sent, token, anon, opened = _open(data["id"], api)
    view = opened.json()
    option = view["options"][0]
    pdv, printer, drawer = option["items"]
    r = anon.post(f"{PUB}{token}/", {
        "action": "accept", "access": view["access"], "option": option["id"], "name": "Carlos Souza",
        "choices": {printer["id"]: {"quantity": "2", "unit_price": "1.00"}, drawer["id"]: {"selected": False},
                    pdv["id"]: {"selected": False, "quantity": "9"}},
    }, format="json")
    assert r.status_code == 200, r.json()
    snap = r.json()["accepted"]
    # Gaveta desmarcada; PDV não é opcional (fica) e não deixa mudar a quantidade; o preço é o do orçamento.
    assert [(i["name"], i["quantity"], i["total"]) for i in snap["items"]] == [
        ("Plano PDV", "1.000", "149.90"), ("Impressora térmica", "2", "1780.00")]
    assert snap["once_total"] == "1780.00" and snap["monthly_total"] == "149.90"
    proposal = Proposal.all_objects.get(pk=data["id"])
    assert proposal.status == "accepted" and proposal.accepted_name == "Carlos Souza"

    # Aceito: não aceita de novo, não recusa e não se edita.
    twice = anon.post(f"{PUB}{token}/", {"action": "decline", "access": view["access"]}, format="json")
    assert twice.status_code == 409
    edit = api.patch(f"{P}{data['id']}/", {"title": "Outro"}, format="json")
    assert edit.status_code == 409


def test_recusa_quantidade_acima_do_maximo_e_opcao_de_outro_orcamento(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    other = _create(ctx, api, tag="2")
    _sent, token, anon, opened = _open(data["id"], api)
    view = opened.json()
    printer = view["options"][0]["items"][1]
    big = anon.post(f"{PUB}{token}/", {"action": "accept", "access": view["access"], "option": view["options"][0]["id"],
                                       "name": "Carlos", "choices": {printer["id"]: {"quantity": "4"}}}, format="json")
    assert big.status_code == 422 and big.json()["error"]["code"] == "proposal_quantity"
    foreign = anon.post(f"{PUB}{token}/", {"action": "accept", "access": view["access"],
                                           "option": other["options"][0]["id"], "name": "Carlos"}, format="json")
    assert foreign.status_code == 422 and foreign.json()["error"]["code"] == "proposal_option"


def test_reenviar_troca_a_senha_e_derruba_o_acesso_antigo(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    first, token, anon, opened = _open(data["id"], api)
    old_access = opened.json()["access"]
    second = api.post(f"{P}{data['id']}/send/", {}, format="json").json()
    assert second["password"] != first["password"]
    new_token = second["url"].rsplit("/", 1)[1]
    assert anon.get(f"{PUB}{token}/").status_code == 422  # link antigo morreu
    stale = anon.post(f"{PUB}{new_token}/", {"action": "view", "access": old_access}, format="json")
    assert stale.status_code == 422 and stale.json()["error"]["code"] == "access_expired"


def test_vencido_rascunho_e_cancelado_nao_aceitam(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    _sent, token, anon, opened = _open(data["id"], api)
    view = opened.json()
    Proposal.all_objects.filter(pk=data["id"]).update(valid_until=timezone.localdate() - timedelta(days=1))
    late = anon.post(f"{PUB}{token}/", {"action": "accept", "access": view["access"], "option": view["options"][1]["id"],
                                        "name": "Carlos"}, format="json")
    assert late.status_code == 409 and late.json()["error"]["code"] == "proposal_expired"
    assert api.post(f"{P}{data['id']}/cancel/").status_code == 200
    assert api.post(f"{P}{data['id']}/reopen/").json()["status"] == "draft"
    assert anon.get(f"{PUB}{token}/").status_code == 422  # rascunho não tem link


def _accept(api, proposal_id):
    _sent, token, anon, opened = _open(proposal_id, api)
    view = opened.json()
    r = anon.post(f"{PUB}{token}/", {"action": "accept", "access": view["access"], "option": view["options"][0]["id"],
                                     "name": "Carlos"}, format="json")
    assert r.status_code == 200, r.json()


def test_aceite_gera_conta_a_receber_e_recorrente_sem_boleto(ctx):
    from starrp.models import InstallmentCharge

    _module(ctx, "finance")
    api = ctx.client()
    data = _create(ctx, api)
    assert api.patch(f"{P}{data['id']}/", {"installments": 2, "first_due_days": 10}, format="json").status_code == 200
    _accept(api, data["id"])

    first_due = timezone.localdate() + timedelta(days=10)
    title = FinancialTitle.all_objects.get(proposal_id=data["id"])
    assert title.kind == "receivable" and title.total == Decimal("1210.00") and title.customer.name == "Padaria Pão Quente"
    dues = [i.due_date for i in title.installments.order_by("number")]
    assert len(dues) == 2 and dues[0] == first_due
    rec = RecurringTitle.all_objects.get(proposal_id=data["id"])
    assert rec.kind == "receivable" and rec.amount == Decimal("149.90") and rec.start_date == first_due
    assert not InstallmentCharge.all_objects.exists()  # nada de boleto
    proposal = Proposal.all_objects.get(pk=data["id"])
    assert proposal.billed_at is not None
    assert Notification.all_objects.filter(entity="proposal", title__contains="aceito", body__contains="Contas geradas").exists()
    # Já gerado: o botão de reserva não gera de novo.
    assert api.post(f"{P}{data['id']}/bill/", {"first_due": "2027-01-10"}, format="json").status_code == 409


def test_so_mensal_gera_so_a_recorrente(ctx):
    _module(ctx, "finance")
    api = ctx.client()
    data = _create(ctx, api)
    _sent, token, anon, opened = _open(data["id"], api)
    view = opened.json()
    anon.post(f"{PUB}{token}/", {"action": "accept", "access": view["access"], "option": view["options"][1]["id"],
                                 "name": "Carlos"}, format="json")
    assert not FinancialTitle.all_objects.filter(proposal_id=data["id"]).exists()
    assert RecurringTitle.all_objects.get(proposal_id=data["id"]).amount == Decimal("149.90")


def test_sem_financeiro_o_aceite_vale_e_a_equipe_gera_depois(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    assert api.post(f"{P}{data['id']}/bill/", {"first_due": "2027-01-10"}, format="json").status_code == 403  # sem o módulo
    _accept(api, data["id"])
    assert Proposal.all_objects.get(pk=data["id"]).status == "accepted"
    assert not FinancialTitle.all_objects.exists() and not RecurringTitle.all_objects.exists()
    assert Notification.all_objects.filter(entity="proposal", body__contains="NÃO geradas").exists()

    _module(ctx, "finance")
    seller = ctx.user("vendedor", "seller")
    assert ctx.client(seller).post(f"{P}{data['id']}/bill/", {"first_due": "2027-01-10"}, format="json").status_code == 403
    r = api.post(f"{P}{data['id']}/bill/", {"first_due": "2027-01-10", "installments": 2}, format="json")
    assert r.status_code == 201, r.json()
    title = FinancialTitle.all_objects.get(pk=r.json()["title"])
    assert [i.due_date for i in title.installments.order_by("number")] == [date(2027, 1, 10), date(2027, 2, 10)]
    rec = RecurringTitle.all_objects.get(pk=r.json()["recurring"])
    assert rec.amount == Decimal("149.90") and rec.due_day == 10
    detail = api.get(f"{P}{data['id']}/").json()
    assert len(detail["billing"]["titles"]) == 1 and len(detail["billing"]["recurring"]) == 1


def test_condicoes_de_pagamento_validadas_e_mostradas_ao_cliente(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    assert api.patch(f"{P}{data['id']}/", {"installments": 0}, format="json").status_code == 400
    assert api.patch(f"{P}{data['id']}/", {"installments": 61}, format="json").status_code == 400
    assert api.patch(f"{P}{data['id']}/", {"first_due_days": 400}, format="json").status_code == 400
    api.patch(f"{P}{data['id']}/", {"installments": 3, "first_due_days": 5}, format="json")
    view = _open(data["id"], api)[3].json()
    assert view["installments"] == 3 and view["first_due_days"] == 5


def test_outra_conta_nao_ve_nem_usa_item_alheio(ctx, other):
    data = _create(ctx)
    _module(other)  # a outra conta também tem o módulo: o que barra é a conta, não o módulo
    assert other.client().get(f"{P}{data['id']}/").status_code == 404
    with other.tenant():
        mine = Customer.objects.create(account=other.account, name="Fora", created_by=other.admin)
    alien = ctx.product("Outro", price="1.00", sku="OUT")
    r = other.client().post(P, {"title": "x", "customer": str(mine.pk),
                                "options": [{"name": "A", "items": [{"variant": str(alien.pk), "quantity": "1"}]}]},
                            format="json")
    assert r.status_code == 400


def test_modulo_desligado_fecha_a_tela_e_o_link(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    _sent, token, anon, opened = _open(data["id"], api)
    assert opened.status_code == 200
    ctx.account.extra_modules = []
    ctx.account.save()
    assert api.get(P).status_code == 403
    assert anon.get(f"{PUB}{token}/").status_code == 422


def test_em_todas_as_filiais_grava_na_filial_escolhida(ctx):
    _module(ctx)
    customer, pdv, printer, drawer = _setup(ctx)
    api = ctx.client()
    api.credentials(HTTP_AUTHORIZATION=api._credentials["HTTP_AUTHORIZATION"], HTTP_X_STORE_ID="*")
    body = _body(customer, pdv, printer, drawer)
    assert api.post(P, body, format="json").status_code == 400  # sem filial: a API pede
    r = api.post(P, {**body, "store": str(ctx.store.pk)}, format="json")
    assert r.status_code == 201, r.json()
    assert r.json()["store"] == str(ctx.store.pk) and r.json()["number"] == 1


def test_link_enviado_mostra_a_senha_de_novo_sem_ir_para_o_historico(ctx):
    from starrp.models import AuditLog

    api = ctx.client()
    data = _create(ctx, api)
    assert api.get(f"{P}{data['id']}/link/").json() == {}  # ainda não enviado
    sent = api.post(f"{P}{data['id']}/send/", {}, format="json").json()
    again = api.get(f"{P}{data['id']}/link/").json()
    assert again["password"] == sent["password"] and again["url"] == sent["url"] and sent["password"] in again["text"]
    assert "password_secret" not in api.get(f"{P}{data['id']}/").json()
    proposal = Proposal.all_objects.get(pk=data["id"])
    assert not hasattr(proposal.history.first(), "password_secret")
    assert not hasattr(proposal.history.first(), "password_hash")
    logs = " ".join(str(row.changes) + row.reason for row in AuditLog.all_objects.filter(object_id=data["id"]))
    assert sent["password"] not in logs


def test_senha_manual_e_link_antigo_morre(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    first = api.post(f"{P}{data['id']}/send/", {}, format="json").json()
    short = api.post(f"{P}{data['id']}/send/", {"password": "a1"}, format="json")
    assert short.status_code == 422 and short.json()["error"]["code"] == "proposal_password"
    manual = api.post(f"{P}{data['id']}/send/", {"password": "padaria-2026"}, format="json").json()
    assert manual["password"] == "PADARIA2026" and manual["url"] != first["url"]
    anon = type(api)()
    old = first["url"].rsplit("/", 1)[1]
    new = manual["url"].rsplit("/", 1)[1]
    assert anon.get(f"{PUB}{old}/").status_code == 422
    ok = anon.post(f"{PUB}{new}/", {"action": "open", "password": "Padaria 2026"}, format="json")
    assert ok.status_code == 200, ok.json()


def test_aceito_mantem_o_link_e_recria_sem_mexer_no_aceite(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    sent, token, anon, opened = _open(data["id"], api)
    view = opened.json()
    anon.post(f"{PUB}{token}/", {"action": "accept", "access": view["access"], "option": view["options"][1]["id"],
                                 "name": "Carlos"}, format="json")
    before = Proposal.all_objects.get(pk=data["id"])

    link = api.get(f"{P}{data['id']}/link/").json()
    assert link["url"] == sent["url"] and link["password"] == sent["password"] and link["status"] == "accepted"
    again = anon.post(f"{PUB}{token}/", {"action": "open", "password": sent["password"]}, format="json").json()
    assert again["accepted"]["option"]["name"] == "Só o PDV"

    # Já vencido e aceito: recria link e senha; o aceite, a validade e a situação ficam.
    Proposal.all_objects.filter(pk=data["id"]).update(valid_until=timezone.localdate() - timedelta(days=3))
    r = api.post(f"{P}{data['id']}/send/", {"days": 30, "password": "NOVA1234"}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["password"] == "NOVA1234" and "aceitou" in r.json()["text"]
    after = Proposal.all_objects.get(pk=data["id"])
    assert after.status == "accepted" and after.valid_until == timezone.localdate() - timedelta(days=3)
    assert after.accepted_snapshot == before.accepted_snapshot and after.accepted_at == before.accepted_at
    assert anon.get(f"{PUB}{token}/").status_code == 422  # link antigo morreu
    new_token = r.json()["url"].rsplit("/", 1)[1]
    reopened = anon.post(f"{PUB}{new_token}/", {"action": "open", "password": "nova1234"}, format="json").json()
    assert reopened["accepted"]["option"]["name"] == "Só o PDV"
    # Continua sem aceitar de novo.
    twice = anon.post(f"{PUB}{new_token}/", {"action": "accept", "access": reopened["access"],
                                             "option": view["options"][0]["id"], "name": "Carlos"}, format="json")
    assert twice.status_code == 409


def test_vencido_sem_resposta_recria_link_com_validade_nova(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    _sent, token, anon, opened = _open(data["id"], api)
    Proposal.all_objects.filter(pk=data["id"]).update(valid_until=timezone.localdate() - timedelta(days=1))
    assert api.get(f"{P}{data['id']}/").json()["expired"] is True
    r = api.post(f"{P}{data['id']}/send/", {"days": 7}, format="json")
    assert r.status_code == 200
    assert Proposal.all_objects.get(pk=data["id"]).valid_until == timezone.localdate() + timedelta(days=7)
    new_token = r.json()["url"].rsplit("/", 1)[1]
    view = anon.post(f"{PUB}{new_token}/", {"action": "open", "password": r.json()["password"]}, format="json").json()
    ok = anon.post(f"{PUB}{new_token}/", {"action": "accept", "access": view["access"], "option": view["options"][1]["id"],
                                          "name": "Carlos"}, format="json")
    assert ok.status_code == 200, ok.json()


def test_cancelado_nao_gera_link(ctx):
    api = ctx.client()
    data = _create(ctx, api)
    api.post(f"{P}{data['id']}/cancel/")
    assert api.post(f"{P}{data['id']}/send/", {}, format="json").status_code == 409


def test_itens_livres_e_adicionais_por_secao(ctx):
    """Item sem catálogo (nome e valor digitados) e adicionais em seções: o cliente marca e o servidor soma."""
    _module(ctx)
    api = ctx.client()
    customer, pdv, _printer, _drawer = _setup(ctx)
    r = api.post(P, {"title": "Sistema", "customer": str(customer.pk), "options": [{"name": "Completo", "items": [
        {"variant": str(pdv.pk), "quantity": "1", "billing": "monthly"},
        {"description": "Implantação", "quantity": "1", "unit_price": "500.00"},
        {"section": "  Adicionais ", "description": "+1 mês de suporte", "quantity": "1", "unit_price": "200.00",
         "optional": True, "selected": False},
        {"section": "Adicionais", "description": "Módulo fiscal", "quantity": "1", "unit_price": "89.90",
         "billing": "monthly", "optional": True, "selected": False},
    ]}]}, format="json")
    assert r.status_code == 201, r.json()
    items = r.json()["options"][0]["items"]
    assert [(i["section"], i["variant"]) for i in items] == [
        ("", str(pdv.pk)), ("", None), ("Adicionais", None), ("Adicionais", None)]
    assert r.json()["options"][0]["once_total"] == "500.00"  # adicionais desmarcados não entram

    _sent, token, anon, opened = _open(r.json()["id"], api)
    view = opened.json()
    option = view["options"][0]
    free = option["items"][1]
    support, fiscal = option["items"][2:]
    assert free["name"] == "Implantação" and free["image"] is None and free["unit"] == ""
    assert support["section"] == "Adicionais"
    accepted = anon.post(f"{PUB}{token}/", {
        "action": "accept", "access": view["access"], "option": option["id"], "name": "Carlos Souza",
        "choices": {support["id"]: {"selected": True}, fiscal["id"]: {"selected": True}},
    }, format="json")
    assert accepted.status_code == 200, accepted.json()
    snap = accepted.json()["accepted"]
    assert snap["once_total"] == "700.00" and snap["monthly_total"] == "239.80"
    assert [i["section"] for i in snap["items"]] == ["", "", "Adicionais", "Adicionais"]


def test_item_livre_exige_nome_e_valor(ctx):
    _module(ctx)
    customer, *_rest = _setup(ctx)
    api = ctx.client()

    def post(item):
        return api.post(P, {"title": "X", "customer": str(customer.pk),
                            "options": [{"name": "A", "items": [{"quantity": "1", **item}]}]}, format="json")

    assert post({"unit_price": "10.00"}).status_code == 400
    assert post({"description": "Suporte"}).status_code == 400
    assert post({"description": "Suporte", "unit_price": "0"}).status_code == 201
