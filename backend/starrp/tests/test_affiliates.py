"""Afiliados: de quem é a venda (campo, código, cliente indicado), a comissão de venda e de mensalidade, a garantia,
os estornos, o pagamento pelo financeiro e o login do afiliado limitado ao que é dele."""
from datetime import timedelta
from decimal import Decimal as D

import pytest
from django.utils import timezone

from starrp.models import (
    Affiliate, AffiliateCommission, Customer, FinancialAccount, FinancialTransaction, RecurringTitle, Sale, UserProfile,
)
from starrp.services import affiliates, finance, recurring, returns
from starrp.tests.test_proposals import P, _accept, _body, _module, _setup

A = "/api/v1"
TODAY = timezone.localdate


@pytest.fixture
def aff(ctx):
    _module(ctx, "affiliates", "finance")
    ctx.customer = Customer.all_objects.create(account=ctx.account, name="Maria Souza")
    ctx.perfume = ctx.product(name="Perfume", price="100.00", track_stock=False)
    ctx.bank = FinancialAccount.all_objects.get(account=ctx.account, name="Banco principal")
    r = ctx.client().post(f"{A}/affiliates/", {"name": "João Indica", "code": "joao-10", "store": str(ctx.store.pk),
                                               "sale_percent": "10", "recurring_percent": "20", "hold_days": 7,
                                               "customer_days": 30}, format="json")
    assert r.status_code == 201, r.json()
    ctx.affiliate = Affiliate.all_objects.get(pk=r.json()["id"])
    return ctx


def sell(ctx, total="100.00", customer=None, **body):
    api = ctx.client()
    sale = api.post(f"{A}/sales/", {"customer": str(customer.pk) if customer else None}, format="json").json()
    api.post(f"{A}/sales/{sale['id']}/items/", {"variant": str(ctx.perfume.pk), "quantity": str(D(total) / 100)},
             format="json")
    if body:
        r = api.post(f"{A}/sales/{sale['id']}/customer/", body, format="json")
        assert r.status_code == 200, r.json()
    r = api.post(f"{A}/sales/{sale['id']}/checkout/", {"payments": [
        {"method": str(ctx.methods["pix"].pk), "amount": total}]}, format="json")
    assert r.status_code == 200, r.json()
    return Sale.all_objects.get(pk=sale["id"])


def rows(ctx):
    return list(AffiliateCommission.all_objects.filter(affiliate=ctx.affiliate).order_by("created_at"))


def test_codigo_no_pdv_gera_comissao_a_liberar_e_indica_o_cliente(aff):
    sale = sell(aff, "200.00", customer=aff.customer, affiliate_code="joao10")
    (row,) = rows(aff)
    assert sale.affiliate == aff.affiliate and row.amount == D("20.00") and row.kind == "sale"
    assert row.available_on == TODAY() + timedelta(days=7) and affiliates.status_of(row) == "holding"
    aff.customer.refresh_from_db()
    assert aff.customer.affiliate == aff.affiliate and aff.customer.affiliated_at == TODAY()

    # Próxima compra do cliente, sem código: é do afiliado que indicou.
    again = sell(aff, "100.00", customer=aff.customer)
    assert again.affiliate == aff.affiliate and len(rows(aff)) == 2


def test_codigo_errado_ou_inativo_e_recusado(aff):
    api = aff.client()
    sale = api.post(f"{A}/sales/", {}, format="json").json()
    assert api.post(f"{A}/sales/{sale['id']}/customer/", {"affiliate_code": "NAOEXISTE"},
                    format="json").status_code == 422
    Affiliate.all_objects.filter(pk=aff.affiliate.pk).update(is_active=False)
    assert api.post(f"{A}/sales/{sale['id']}/customer/", {"affiliate": str(aff.affiliate.pk)},
                    format="json").status_code == 422


def test_cliente_indicado_fora_do_prazo_nao_gera(aff):
    Customer.all_objects.filter(pk=aff.customer.pk).update(affiliate=aff.affiliate,
                                                            affiliated_at=TODAY() - timedelta(days=31))
    sale = sell(aff, customer=aff.customer)
    assert sale.affiliate is None and rows(aff) == []


def test_devolucao_no_prazo_anula_e_cancelamento_desfaz(aff):
    sale = sell(aff, "300.00", customer=aff.customer, affiliate=str(aff.affiliate.pk))
    done = returns.complete(returns.create(sale, aff.admin, [{"sale_item": sale.items.get(), "quantity": D(1)}],
                                           reason="troca"), aff.admin)
    assert done.status == "completed"
    original, back = rows(aff)
    assert back.amount == D("-10.00") and back.available_on == original.available_on  # liberam juntas
    assert affiliates.summary(aff.affiliate)["to_release"] == D("20.00")

    other = sell(aff, "100.00", affiliate=str(aff.affiliate.pk))
    assert aff.client().post(f"{A}/sales/{other.pk}/cancel/", {"reason": "desistiu"}, format="json").status_code == 200
    assert AffiliateCommission.all_objects.get(sale=other).status == "cancelled"


def test_paga_so_o_liberado_e_estorno_do_pagamento_reabre(aff):
    sell(aff, "100.00", affiliate=str(aff.affiliate.pk))
    api = aff.client()
    url = f"{A}/affiliates/{aff.affiliate.pk}/payout/"
    assert api.post(url, {"financial_account": str(aff.bank.pk)}, format="json").status_code == 422  # na garantia
    AffiliateCommission.all_objects.update(available_on=TODAY())
    paid = api.post(url, {"financial_account": str(aff.bank.pk)}, format="json")
    assert paid.status_code == 201 and paid.json()["total"] == "10.00"
    tx = FinancialTransaction.all_objects.get(pk=paid.json()["transaction"])
    assert tx.kind == "out" and tx.category is not None and "omiss" in tx.category.name
    assert affiliates.summary(aff.affiliate)["paid"] == D("10.00")

    from starrp.services import ledger

    ledger.reverse(tx, description="errado", user=aff.admin)
    assert AffiliateCommission.all_objects.get().status == "pending"


def test_venda_paga_cancelada_vira_desconto(aff):
    sale = sell(aff, "100.00", affiliate=str(aff.affiliate.pk))
    AffiliateCommission.all_objects.update(available_on=TODAY())
    affiliates.pay(aff.account, aff.affiliate, aff.bank, aff.admin)
    assert aff.client().post(f"{A}/sales/{sale.pk}/cancel/", {"reason": "erro"}, format="json").status_code == 200
    paid, back = rows(aff)
    assert paid.status == "paid" and back.amount == D("-10.00") and back.status == "pending"


def test_mensalidade_rende_pelo_prazo_e_baixa_desfeita_estorna(aff):
    Affiliate.all_objects.filter(pk=aff.affiliate.pk).update(recurring_months=2)
    aff.affiliate.refresh_from_db()
    Customer.all_objects.filter(pk=aff.customer.pk).update(affiliate=aff.affiliate, affiliated_at=TODAY())
    start = TODAY().replace(day=1) - timedelta(days=62)
    r = aff.client().post(f"{A}/finance/recurring/", {
        "kind": "receivable", "description": "Mensalidade", "customer": str(aff.customer.pk), "amount": "200.00",
        "start_date": str(start), "due_day": 1, "frequency": "monthly"}, format="json")
    assert r.status_code == 201, r.json()
    rec = RecurringTitle.all_objects.get(pk=r.json()["id"])
    assert rec.affiliate == aff.affiliate  # herdou do cliente indicado
    titles = sorted(recurring.generate_one(rec), key=lambda t: t.recurring_period)
    assert len(titles) >= 3
    parts = [t.installments.get() for t in titles[:3]]
    for part in parts:
        finance.settle(part, aff.bank, part.balance, aff.admin)
    got = [r for r in rows(aff) if r.kind == "recurring"]
    assert [r.amount for r in got] == [D("40.00"), D("40.00")]  # a 3ª passou das 2 mensalidades

    finance.unsettle(parts[0], aff.admin, "errado")
    assert AffiliateCommission.all_objects.get(settlement__installment=parts[0], reversal_of=None).status == "cancelled"


def test_orcamento_do_afiliado_rende_na_baixa(aff):
    api = aff.client()
    customer, pdv, printer, drawer = _setup(aff)
    body = {**_body(customer, pdv, printer, drawer), "affiliate": str(aff.affiliate.pk)}
    data = api.post(P, body, format="json").json()
    _accept(api, data["id"])
    rec = RecurringTitle.all_objects.get(proposal_id=data["id"])
    assert rec.affiliate == aff.affiliate
    title = rec.proposal.titles.exclude(recurring__isnull=False).get()
    part = title.installments.order_by("number").first()
    part = finance.settle(part, aff.bank, part.balance, aff.admin)
    row = AffiliateCommission.all_objects.get(kind="proposal")
    assert row.amount == (part.paid_amount * D("0.10")).quantize(D("0.01"))


# ── Login do afiliado ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def portal(aff):
    r = aff.client().patch(f"{A}/affiliates/{aff.affiliate.pk}/", {"username": "joao.afiliado", "password": "S3nha!forte9"},
                           format="json")
    assert r.status_code == 200, r.json()
    aff.affiliate.refresh_from_db()
    aff.portal = aff.client(aff.affiliate.user)
    return aff


def test_login_ve_o_painel_e_nada_da_loja(portal):
    api = portal.portal
    me = api.get(f"{A}/me/").json()
    assert me["affiliate"]["code"] == "JOAO10" and me["role"]["code"] == "affiliate"
    sell(portal, "100.00", affiliate=str(portal.affiliate.pk))
    summary = api.get(f"{A}/affiliate-portal/summary/").json()
    assert summary["to_release"] == "10.00" and summary["proposals"] is True
    assert api.get(f"{A}/affiliate-portal/commissions/").json()["count"] == 1
    for url in ("/sales/", "/affiliates/", "/affiliate-commissions/", "/commissions/", "/finance/titles/"):
        assert api.get(f"{A}{url}").status_code == 403, url
    assert api.post(f"{A}/sales/", {}, format="json").status_code == 403


def test_login_ve_a_base_de_clientes_e_edita_so_os_que_criou(portal):
    api = portal.portal
    customer, *_ = _setup(portal)  # cliente da loja, sem indicação
    listed = {c["id"]: c for c in api.get(f"{A}/customers/").json()["results"]}
    assert str(customer.pk) in listed and listed[str(customer.pk)]["can_edit"] is False
    shown = api.get(f"{A}/customers/{customer.pk}/").json()
    assert shown["name"] == customer.name and "credit_balance" not in shown
    assert api.patch(f"{A}/customers/{customer.pk}/", {"name": "Outro"}, format="json").status_code == 404
    assert api.delete(f"{A}/customers/{customer.pk}/").status_code == 403

    # Mas acrescenta um endereço (para a entrega do pedido), sem mexer nos que existem.
    before = customer.addresses.count()
    added = api.post(f"{A}/customers/{customer.pk}/add-address/", {"zip_code": "01310-100", "street": "Av. Paulista",
                                                                   "number": "1000", "city": "São Paulo", "state": "SP"},
                     format="json")
    assert added.status_code == 201, added.json()
    assert customer.addresses.count() == before + 1
    customer.refresh_from_db()
    assert customer.name != "Outro" and customer.affiliate is None

    mine = api.post(f"{A}/customers/", {"name": "Padaria do João"}, format="json").json()
    assert api.get(f"{A}/customers/{mine['id']}/").json()["can_edit"] is True
    assert api.patch(f"{A}/customers/{mine['id']}/", {"phone": "11999990000"}, format="json").status_code == 200


def test_login_so_ve_e_cria_os_proprios_orcamentos(portal):
    api = portal.portal
    staff = portal.client()
    customer, pdv, printer, drawer = _setup(portal)  # cliente da loja, sem indicação
    mine = api.post(f"{A}/customers/", {"name": "Padaria do João", "affiliate": None}, format="json")
    assert mine.status_code == 201, mine.json()
    created = Customer.all_objects.get(pk=mine.json()["id"])
    assert created.affiliate == portal.affiliate and created.affiliated_at == TODAY()

    # A base é a mesma que ele vê: orçamento também para cliente da loja (o orçamento fica dele).
    other = api.post(P, _body(customer, pdv, printer, drawer), format="json")
    assert other.status_code == 201 and other.json()["affiliate"] == str(portal.affiliate.pk)
    ok = api.post(P, _body(created, pdv, printer, drawer), format="json")
    assert ok.status_code == 201, ok.json()
    proposal = ok.json()
    assert proposal["affiliate"] == str(portal.affiliate.pk)
    staff_one = staff.post(P, _body(customer, pdv, printer, drawer), format="json").json()
    ids = [p["id"] for p in api.get(P).json()["results"]]
    assert set(ids) == {proposal["id"], other.json()["id"]} and api.get(f"{P}{staff_one['id']}/").status_code == 404
    assert api.post(f"{P}{proposal['id']}/send/", {}, format="json").status_code == 200
    assert api.post(f"{P}{proposal['id']}/bill/", {"first_due": "2027-01-10"}, format="json").status_code == 403
    assert api.delete(f"{P}{proposal['id']}/").status_code == 403
    # Nem tenta se passar por outro afiliado.
    assert api.patch(f"{P}{proposal['id']}/", {"affiliate": None}, format="json").json()["affiliate"] == \
        str(portal.affiliate.pk)


def test_sem_modulo_de_orcamentos_o_login_nao_ve_orcamentos(portal):
    _module(portal, "affiliates")  # tira proposals
    portal.account.extra_modules = ["affiliates", "finance"]
    portal.account.save()
    assert portal.portal.get(P).status_code == 403
    assert portal.portal.get(f"{A}/affiliate-portal/summary/").json()["proposals"] is False


def test_afiliado_desativado_perde_o_login(portal):
    assert portal.client().patch(f"{A}/affiliates/{portal.affiliate.pk}/", {"is_active": False},
                                 format="json").status_code == 200
    portal.affiliate.user.refresh_from_db()
    assert portal.affiliate.user.is_active is False


def test_perfil_afiliado_nao_se_da_pela_tela_de_usuarios(portal):
    api = portal.client()
    role = portal.user_role("affiliate")
    r = api.post(f"{A}/users/", {"username": "x", "password": "S3nha!forte9", "role": role.pk,
                                 "stores": [str(portal.store.pk)]}, format="json")
    assert r.status_code == 400 and "role" in r.json().get("errors", r.json()) or r.status_code == 400
    profile = UserProfile.all_objects.get(user=portal.affiliate.user)
    seller = portal.user_role("seller")
    r = api.patch(f"{A}/users/{profile.pk}/", {"extra_roles": [seller.pk]}, format="json")
    assert r.status_code == 400


def test_cpf_ou_cnpj_conforme_o_tipo(aff):
    api = aff.client()
    base = {"store": str(aff.store.pk), "name": "X"}
    assert api.post(f"{A}/affiliates/", {**base, "code": "AAA1", "document": "111.111.111-11"},
                    format="json").status_code == 400
    ok = api.post(f"{A}/affiliates/", {**base, "code": "AAA2", "document": "529.982.247-25"}, format="json")
    assert ok.status_code == 201 and ok.json()["document"] == "52998224725"
    no_name = api.post(f"{A}/affiliates/", {**base, "code": "AAA3", "person_type": "J", "document": "11.222.333/0001-81"},
                       format="json")
    assert no_name.status_code == 400  # sem razão social
    pj = api.post(f"{A}/affiliates/", {**base, "code": "AAA4", "person_type": "J", "legal_name": "Indica LTDA",
                                       "document": "11.222.333/0001-81"}, format="json")
    assert pj.status_code == 201, pj.json()
    assert api.post(f"{A}/affiliates/", {**base, "code": "AAA5", "person_type": "J", "legal_name": "Y",
                                         "document": "529.982.247-25"}, format="json").status_code == 400
    assert api.post(f"{A}/affiliates/", {**base, "code": "aaa-4"}, format="json").status_code == 400  # código repetido


def test_sem_o_modulo_nada_de_afiliado(ctx):
    assert ctx.client().get(f"{A}/affiliates/").status_code == 403


def test_outra_conta_nao_ve(aff, other):
    other.account.extra_modules = ["affiliates"]
    other.account.save()
    assert other.client().get(f"{A}/affiliates/{aff.affiliate.pk}/").status_code == 404
    assert other.client().get(f"{A}/affiliates/").json()["count"] == 0


def test_login_cria_o_perfil_afiliado_se_a_conta_ainda_nao_tem(aff):
    """Conta que não passou pelo `sync_permissions` depois do módulo: o login sai mesmo assim (antes: erro 500)."""
    from starrp.models import Role

    Role.all_objects.filter(account=aff.account, code="affiliate").delete()
    r = aff.client().patch(f"{A}/affiliates/{aff.affiliate.pk}/", {"username": "joao.indica", "password": "Indica#2026x"},
                           format="json")
    assert r.status_code == 200, r.json()
    profile = UserProfile.all_objects.get(user__username="joao.indica")
    assert profile.role.code == "affiliate" and profile.role.permissions.filter(code="affiliate_portal.view").exists()


def test_relatorios_de_afiliacao_somam_venda_comissao_e_indicado(aff):
    sell(aff, "200.00", customer=aff.customer, affiliate_code="joao10")
    api = aff.client()
    perf = api.get(f"{A}/reports/book/afiliados/").json()
    assert D(perf["kpis"][0]["value"]) == D("200.00") and perf["kpis"][4]["value"] == 1
    table = next(b for b in perf["blocks"] if b["type"] == "table")
    assert table["rows"][0]["name"] == "João Indica" and D(table["rows"][0]["commission"]) == D("20.00")

    comm = api.get(f"{A}/reports/book/comissoes-de-afiliados/").json()
    assert D(comm["kpis"][0]["value"]) == D("20.00") and D(comm["kpis"][1]["value"]) == D("20.00")

    cust = api.get(f"{A}/reports/book/clientes-indicados/", {"affiliate": str(aff.affiliate.pk)}).json()
    assert cust["kpis"][0]["value"] == 1 and D(cust["kpis"][3]["value"]) == D("200.00")


def test_relatorios_de_afiliacao_exigem_o_modulo(ctx):
    assert ctx.client().get(f"{A}/reports/book/afiliados/").status_code in (403, 404)


# ── Pedido montado pelo afiliado: a loja recebe ──────────────────────────────────────────────────────────────

O = f"{A}/affiliate-portal/orders/"


def _my_customer(portal):
    r = portal.portal.post(f"{A}/customers/", {"name": "Cliente do João"}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()["id"]


def test_afiliado_monta_pedido_e_a_loja_recebe(portal):
    api, staff = portal.portal, portal.client()
    order = api.post(O, {"customer": _my_customer(portal), "notes": "entregar à tarde",
                         "items": [{"variant": str(portal.perfume.pk), "quantity": "2"}]}, format="json")
    assert order.status_code == 201, order.json()
    body = order.json()
    assert body["status"] == "draft" and body["total"] == "200.00" and body["mine"] is True
    assert "unit_cost" not in body["items"][0]
    sale = Sale.all_objects.get(pk=body["id"])
    assert sale.affiliate == portal.affiliate and sale.seller is None and "entregar à tarde" in sale.notes
    assert not rows(portal)  # comissão só quando a loja conclui

    # O caixa retoma o pedido guardado, recebe e conclui: a comissão do afiliado nasce.
    assert staff.post(f"{A}/sales/{sale.pk}/resume/", {}, format="json").status_code == 200
    r = staff.post(f"{A}/sales/{sale.pk}/checkout/", {"payments": [
        {"method": str(portal.methods["pix"].pk), "amount": "200.00"}]}, format="json")
    assert r.status_code == 200, r.json()
    (row,) = rows(portal)
    assert row.amount == D("20.00") and row.sale_id == sale.pk
    listed = api.get(O).json()["results"]
    assert [o["situation"] for o in listed] == ["Concluído"]
    # Concluída, não cancela mais pelo afiliado.
    assert api.post(f"{O}{sale.pk}/cancel/", {}, format="json").status_code >= 400


def test_pedido_do_afiliado_sem_preco_proprio_e_retirada_por_padrao(portal):
    api = portal.portal
    item = {"variant": str(portal.perfume.pk), "quantity": "1", "unit_price": "1.00", "discount": "50"}
    assert api.post(O, {"customer": _my_customer(portal), "items": []}, format="json").status_code == 400
    # Cliente da loja (não indicado por ele) também vale: ele vê a base toda.
    ok = api.post(O, {"customer": str(portal.customer.pk), "items": [item]}, format="json")
    assert ok.status_code == 201, ok.json()
    assert ok.json()["total"] == "100.00"  # preço do catálogo, sem desconto
    assert ok.json()["delivery"]["kind"] == "pickup"


def test_pedido_do_afiliado_com_entrega_no_endereco_do_cliente(portal):
    from starrp.models import CustomerAddress, FreightTable

    api = portal.portal
    table = FreightTable.all_objects.create(account=portal.account, name="Motoboy", kind="zip_range")
    table.ranges.create(account=portal.account, zip_start="01000000", zip_end="01999999", value="15.00", lead_days=1)
    customer = _my_customer(portal)
    address = api.post(f"{A}/customers/{customer}/add-address/", {"zip_code": "01310100", "street": "Av. Paulista",
                                                                  "number": "1000", "city": "São Paulo", "state": "SP"},
                       format="json").json()
    quotes = api.get(f"{O}quote/", {"customer": customer, "address": address["id"]}).json()
    assert any(q["table"] == str(table.pk) and q["value"] == "15.00" for q in quotes), quotes
    order = api.post(O, {"customer": customer, "delivery": {"address": address["id"], "table": str(table.pk)},
                         "items": [{"variant": str(portal.perfume.pk), "quantity": "1"}]}, format="json")
    assert order.status_code == 201, order.json()
    body = order.json()
    assert body["freight"] == "15.00" and body["total"] == "115.00" and body["delivery"]["kind"] == "delivery"
    # Endereço de outro cliente não vale.
    other = CustomerAddress.all_objects.create(account=portal.account, customer=portal.customer, zip_code="01310100",
                                              street="Rua X", number="1", city="São Paulo", state="SP")
    bad = api.post(O, {"customer": customer, "delivery": {"address": str(other.pk), "table": str(table.pk)},
                       "items": [{"variant": str(portal.perfume.pk), "quantity": "1"}]}, format="json")
    assert bad.status_code == 422 and "endereço" in str(bad.json()).lower(), bad.json()


def test_afiliado_cancela_o_proprio_pedido_so_antes_da_loja_retomar(portal):
    api, staff = portal.portal, portal.client()
    customer = _my_customer(portal)
    first = api.post(O, {"customer": customer, "items": [{"variant": str(portal.perfume.pk), "quantity": "1"}]},
                     format="json").json()
    r = api.post(f"{O}{first['id']}/cancel/", {"reason": "cliente desistiu"}, format="json")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"

    second = api.post(O, {"customer": customer, "items": [{"variant": str(portal.perfume.pk), "quantity": "1"}]},
                      format="json").json()
    staff.post(f"{A}/sales/{second['id']}/resume/", {}, format="json")
    assert api.post(f"{O}{second['id']}/cancel/", {}, format="json").status_code >= 400


def test_equipe_nao_usa_a_rota_de_pedidos_do_afiliado(aff):
    assert aff.client().get(O).status_code == 403


def test_rota_de_pedidos_nao_abre_historico_nem_anexos(portal):
    api = portal.portal
    order = api.post(O, {"customer": _my_customer(portal), "items": [{"variant": str(portal.perfume.pk), "quantity": "1"}]},
                     format="json").json()
    for url in ("history/", "documents/", "sharing/"):
        assert api.get(f"{O}{order['id']}/{url}").status_code == 403, url
    assert api.post(f"{O}{order['id']}/documents/", {}, format="multipart").status_code == 403
