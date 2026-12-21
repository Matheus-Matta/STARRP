"""Fidelidade: cashback por faixa e por forma de pagamento, validade, pontos, estornos, mensagens automáticas ao cliente,
modelos editáveis, crediário (excedente, multa, atraso) e a busca de produto pelo código de barras."""
from datetime import timedelta
from decimal import Decimal as D
from unittest import mock

import pytest
from django.core import mail
from django.utils import timezone

from starrp.models import (
    Customer, CustomerCredit, CustomerPoints, FinancialAccount, Installment, Integration, LoyaltyProgram, MessageTemplate,
    OutboundMessage, Sale, StoreRule,
)
from starrp.services import loyalty, loyalty_messages, media, message_templates, returns, wallet
from starrp.tests.test_customer_messages import DNS, email_on, PUBLIC, STARCHATS, FakeStarChats
from starrp.tests.test_images import png

A = "/api/v1"
PROGRAM = f"{A}/loyalty/program/"


@pytest.fixture(autouse=True)
def public_dns():
    with mock.patch(DNS, return_value=PUBLIC):
        yield


@pytest.fixture
def shop(ctx):
    ctx.customer = Customer.all_objects.create(account=ctx.account, name="Maria Souza", email="maria@example.com",
                                               phone="81999990000", credit_limit=D("1000"))
    ctx.perfume = ctx.product(name="Perfume", price="100.00", track_stock=False)
    return ctx


def setup_program(ctx, **values):
    r = ctx.client().patch(PROGRAM, {"cashback_enabled": True, "cashback_percent": "5", "cashback_days": 60, **values},
                           format="json")
    assert r.status_code == 200, r.json()
    return r.json()


def sell(ctx, total="100.00", kind="pix", payments=None, **payment):
    """Vende `total` em perfume para o cliente; `payments` = [(forma, valor)]."""
    api = ctx.client()
    sale = api.post(f"{A}/sales/", {"customer": str(ctx.customer.pk)}, format="json").json()
    r = api.post(f"{A}/sales/{sale['id']}/items/", {"variant": str(ctx.perfume.pk), "quantity": str(D(total) / 100)},
                 format="json")
    assert r.status_code in (200, 201), r.json()
    rows = [{"method": str(ctx.methods[k].pk), "amount": str(v), **payment} for k, v in payments or [(kind, total)]]
    r = api.post(f"{A}/sales/{sale['id']}/checkout/", {"payments": rows}, format="json")
    assert r.status_code == 200, r.json()
    return Sale.all_objects.get(pk=sale["id"])


def balance(ctx):
    return wallet.credit_balance(ctx.customer)


def age(model, days):
    """O extrato inteiro envelhece `days` dias (a validade junto)."""
    for row in model.all_objects.all():
        model.all_objects.filter(pk=row.pk).update(
            created_at=row.created_at - timedelta(days=days),
            expires_at=row.expires_at and row.expires_at - timedelta(days=days))


# ── Cashback ─────────────────────────────────────────────────────────────────

def test_desligado_nao_da_nada_e_so_admin_configura(shop):
    sell(shop)
    assert balance(shop) == 0
    assert shop.client(shop.user("caixa", "cashier")).get(PROGRAM).status_code == 403


def test_cashback_da_compra_com_validade(shop):
    setup_program(shop)
    sale = sell(shop, "200.00")
    row = CustomerCredit.all_objects.get()
    assert (row.kind, row.amount, row.sale_id) == ("cashback", D("10.00"), sale.pk)
    assert row.expires_at == timezone.localdate() + timedelta(days=60)
    body = shop.client().get(f"{A}/sales/{sale.pk}/").json()
    assert body["loyalty"]["cashback"] == "10.00" and body["loyalty"]["credit_balance"] == "10.00"


def test_faixas_formas_de_pagamento_minimo_e_teto(shop):
    pix, cash, card = (str(shop.methods[k].pk) for k in ("pix", "cash", "credit_card"))
    setup_program(shop, cashback_tiers=[{"min": "500", "percent": "10"}, {"min": "200", "percent": "7"}],
                  cashback_methods={card: "1", cash: "0"}, cashback_min_sale="50", cashback_max_amount="60")
    rules = loyalty.program(shop.account.pk)
    assert [t["min"] for t in rules.cashback_tiers] == ["200.00", "500.00"]
    for total, payments, expected in (
            ("40.00", [("pix", 40)], 0), ("100.00", [("pix", 100)], 5), ("200.00", [("pix", 200)], 14),
            ("500.00", [("pix", 500)], 50), ("900.00", [("pix", 900)], 60), ("100.00", [("cash", 100)], 0),
            ("300.00", [("pix", 200), ("credit_card", 100)], 15)):
        sale = sell(shop, total, payments=payments)
        assert loyalty.earned(sale)[0] == expected, (total, payments)
    assert pix not in rules.cashback_methods


def test_frete_nao_rende_e_nao_come_ponto(shop):
    setup_program(shop, points_enabled=True)
    sale = sell(shop)
    Sale.all_objects.filter(pk=sale.pk).update(freight=10, total=110)
    sale.payments.update(amount=110)
    assert loyalty.estimate(loyalty.program(shop.account.pk), Sale.all_objects.get(pk=sale.pk)) == (5, 100)


def test_pago_com_credito_nao_rende_e_crediario_nasce_sem_cashback(shop):
    setup_program(shop)
    CustomerCredit.all_objects.create(account=shop.account, customer=shop.customer, kind="adjustment", amount=40)
    assert loyalty.earned(sell(shop, payments=[("store_credit", 40), ("pix", 60)]))[0] == 3
    assert loyalty.earned(sell(shop, kind="installment_plan"))[0] == 0


def test_credito_vencido_sai_do_saldo_da_lista_e_do_pdv(shop):
    setup_program(shop)
    sell(shop, "200.00")
    age(CustomerCredit, 61)
    assert balance(shop) == 0
    rows = shop.client().get(f"{A}/customers/").json()["results"]
    assert next(r for r in rows if r["id"] == str(shop.customer.pk))["credit_balance"] == "0.00"
    snapshot = shop.client().get(f"{A}/pdv/catalog-snapshot/").json()["customers"]
    assert next(r for r in snapshot if r["id"] == str(shop.customer.pk))["credit_balance"] == "0.00"
    assert wallet.expire_all() == 1 and wallet.expire_all() == 0  # escreve "Expirou" uma vez
    assert [r.amount for r in CustomerCredit.all_objects.filter(kind="expiration")] == [D("-10.00")]
    assert balance(shop) == 0


def test_usa_primeiro_o_que_vence_antes(shop):
    today = timezone.localdate()
    for amount, days in ((30, None), (20, 40), (10, 5)):
        CustomerCredit.all_objects.create(account=shop.account, customer=shop.customer, kind="adjustment", amount=amount,
                                          expires_at=days and today + timedelta(days=days))
    sell(shop, payments=[("store_credit", 15), ("pix", 85)])
    assert wallet.expiring(CustomerCredit, shop.customer.pk) == [(today + timedelta(days=40), D("15.00"))]
    assert balance(shop) == 45


def test_cancelar_devolver_e_trocar_pagamento_acertam_o_cashback(shop):
    cash = str(shop.methods["cash"].pk)
    setup_program(shop, cashback_methods={cash: "0"}, points_enabled=True)
    api = shop.client()
    cancelled = sell(shop, "200.00")
    assert api.post(f"{A}/sales/{cancelled.pk}/cancel/", {"reason": "desistiu"}, format="json").status_code == 200
    assert loyalty.earned(cancelled) == (0, 0)

    sale = sell(shop, "300.00")
    for expected in ((10, 200), (5, 100), (0, 0)):
        done = returns.complete(returns.create(sale, shop.admin, [{"sale_item": sale.items.get(), "quantity": D(1)}],
                                               reason="troca"), shop.admin)
        assert done.status == "completed" and loyalty.earned(sale) == expected

    wrong = sell(shop, "100.00")
    payment = wrong.payments.get()
    r = api.post(f"{A}/sales/{wrong.pk}/payments/{payment.pk}/change/", {"method": str(shop.methods["debit_card"].pk),
                                                                       "reason": "era débito"}, format="json")
    assert r.status_code == 200, r.json()
    assert loyalty.earned(wrong) == (5, 100)  # mesmo %: nada muda


def test_venda_antes_do_programa_nao_ganha_na_troca_de_pagamento(shop):
    sale = sell(shop)
    setup_program(shop)
    shop.client().post(f"{A}/sales/{sale.pk}/payments/{sale.payments.get().pk}/change/",
                       {"method": str(shop.methods["debit_card"].pk), "reason": "x"}, format="json")
    assert loyalty.earned(sale) == (0, 0)


def test_estorno_de_cashback_ja_vencido_nao_deixa_divida(shop):
    setup_program(shop)
    sale = sell(shop)
    age(CustomerCredit, 61)
    wallet.expire_all()
    loyalty.sale_cancelled(sale)
    assert balance(shop) == 0
    assert sum(r.amount for r in CustomerCredit.all_objects.all()) == 0  # o extrato fecha


def test_configuracao_recusa_valores_errados(shop, other):
    api = shop.client()
    for body in ({"cashback_percent": "101"}, {"cashback_tiers": [{"min": "10", "percent": "1"}, {"min": "10", "percent": "2"}]},
                 {"cashback_methods": {str(other.methods["pix"].pk): "5"}}, {"cashback_methods": {"abc": "5"}},
                 {"points_block": 0}, {"points_spend": "0"}, {"reminder_days": [-1]}, {"cashback_min_sale": "-1"}):
        assert api.patch(PROGRAM, body, format="json").status_code == 400, body
    assert not LoyaltyProgram.all_objects.filter(account=other.account).exists()


def test_credito_concedido_e_devolucao_com_validade_padrao(shop):
    setup_program(shop, credit_days=90)
    api, url, today = shop.client(), f"{A}/customers/{shop.customer.pk}/grant-credit/", timezone.localdate()
    assert api.post(url, {"amount": "10", "reason": "brinde"}, format="json").json()["expires_at"] == str(today + timedelta(90))
    assert api.post(url, {"amount": "10", "reason": "brinde", "expires_at": None}, format="json").json()["expires_at"] is None
    assert api.post(url, {"amount": "1", "reason": "brinde", "expires_at": "2020-01-01"}, format="json").status_code == 400
    sale = sell(shop)
    returns.complete(returns.create(sale, shop.admin, [{"sale_item": sale.items.get(), "quantity": D(1)}], reason="x"), shop.admin)
    assert CustomerCredit.all_objects.get(kind="return").expires_at == today + timedelta(90)


# ── Pontos ───────────────────────────────────────────────────────────────────

def test_pontos_viram_credito_em_blocos(shop):
    setup_program(shop, cashback_enabled=False, points_enabled=True, points_spend="2", points_block=100, points_value="5",
                  points_credit_days=30)
    sell(shop, "500.00")
    cashier = shop.client(shop.user("caixa", "cashier"))
    url = f"{A}/customers/{shop.customer.pk}"
    info = cashier.get(f"{url}/wallet/").json()
    assert (info["points"], info["redeemable_points"], info["redeemable_value"]) == (250, 200, "10.00")
    assert cashier.post(f"{url}/redeem-points/", {"points": 150}, format="json").status_code == 422
    assert cashier.post(f"{url}/redeem-points/", {"points": 300}, format="json").status_code == 422
    r = cashier.post(f"{url}/redeem-points/", {}, format="json")
    assert r.status_code == 201 and (r.json()["points"], r.json()["credit"]) == (50, "10.00")
    assert CustomerCredit.all_objects.get().expires_at == timezone.localdate() + timedelta(days=30)
    assert cashier.post(f"{url}/redeem-points/", {}, format="json").status_code == 422
    assert CustomerPoints.all_objects.count() == 2


def test_dados_de_outra_conta_nao_aparecem(shop, other):
    setup_program(shop, points_enabled=True)
    sell(shop)
    api = other.client()
    assert api.get(f"{A}/loyalty/points/").json()["results"] == []
    assert api.get(f"{A}/customers/{shop.customer.pk}/wallet/").status_code == 404


# ── Mensagens ────────────────────────────────────────────────────────────────

ACTIONS = ["cashback_earned", "cashback_expiring", "winback", "sale_receipt"]


def smtp(ctx, purposes):
    email_on(ctx, purposes)
    return Integration.all_objects.create(
        account=ctx.account, kind="email_smtp", name="E-mail", is_active=True, purposes=purposes, rules={p: {} for p in purposes},
        fields={"host": "smtp.example.com", "port": "587", "security": "starttls", "username": "u", "password": "p",
                "from_email": "loja@example.com"})


def starchats(ctx, purposes):
    return Integration.all_objects.create(
        account=ctx.account, kind="starchats", name="WhatsApp", is_active=True, purposes=purposes, rules={p: {} for p in purposes},
        fields={"base_url": "https://chat.loja.com", "account_id": "12", "api_token": "tok", "inbox_id": "3",
                "cashback_template": "cashback", "expiring_template": "vencendo", "winback_template": "volta",
                "receipt_template": "recibo", "receipt_params": "cliente,itens"})


def templates_sent(fake):
    return [c[2]["template_params"] for c in fake.calls if c[1].endswith("/messages")]


def test_compra_avisa_cashback_e_saldo_pelo_whatsapp_uma_vez(shop, django_capture_on_commit_callbacks):
    setup_program(shop, points_enabled=True)
    starchats(shop, ["cashback_earned", "sale_receipt"])
    fake = FakeStarChats()
    with mock.patch(STARCHATS, fake), django_capture_on_commit_callbacks(execute=True):
        sale = sell(shop)
    day = timezone.localdate() + timedelta(days=60)
    earned, receipt = templates_sent(fake)
    assert earned["name"] == "cashback" and earned["processed_params"]["body"] == {
        "1": "Maria", "2": "R$ 5,00 de cashback e 100 pontos", "3": "R$ 5,00", "4": f"{day:%d/%m/%Y}"}
    assert receipt["processed_params"]["body"] == {"1": "Maria", "2": "1x Perfume: R$ 100,00"}
    with mock.patch(STARCHATS, fake):
        assert loyalty_messages.sale_completed(sale.pk) == 0
    assert OutboundMessage.all_objects.filter(sale=sale, status="sent").count() == 2


def test_lembretes_7_5_e_3_dias_antes_do_vencimento(shop):
    setup_program(shop)
    starchats(shop, ["cashback_expiring"])
    sell(shop, "200.00")
    today, fake = timezone.localdate(), FakeStarChats()
    with mock.patch(STARCHATS, fake):
        sent = [60 - d for d in range(1, 61) for _ in range(2) if loyalty_messages.daily(today + timedelta(days=d))]
    assert sent == [7, 5, 3]
    assert [t["processed_params"]["body"]["4"] for t in templates_sent(fake)] == ["7", "5", "3"]
    assert templates_sent(fake)[0]["processed_params"]["body"]["2"] == "R$ 10,00"
    assert templates_sent(fake)[0]["category"] == "MARKETING"


def test_credito_ja_usado_nao_e_lembrado(shop):
    setup_program(shop, cashback_methods={})
    smtp(shop, ["cashback_expiring"])
    sell(shop, "200.00")
    sell(shop, payments=[("store_credit", 10), ("pix", 90)])  # gastou os R$ 10 e ganhou 4,50 no mesmo vencimento
    assert loyalty_messages.daily(timezone.localdate() + timedelta(days=53)) == 1
    assert "R$ 4,50" in mail.outbox[0].body


def test_convite_para_voltar_uma_vez_por_ausencia(shop):
    setup_program(shop, winback_days=30)
    smtp(shop, ["winback"])
    sell(shop)
    today = timezone.localdate()
    assert [d for d in range(28, 33) for _ in range(2) if loyalty_messages.daily(today + timedelta(days=d))] == [30]
    assert mail.outbox[0].subject == "Maria, sentimos a sua falta"


def test_quem_nao_aceita_so_recebe_o_comprovante(shop, django_capture_on_commit_callbacks):
    setup_program(shop)
    smtp(shop, ACTIONS)
    Customer.all_objects.filter(pk=shop.customer.pk).update(accepts_marketing=False)
    with django_capture_on_commit_callbacks(execute=True):
        sell(shop)
    loyalty_messages.daily(timezone.localdate() + timedelta(days=53))
    loyalty_messages.daily(timezone.localdate() + timedelta(days=45))
    assert [m.subject.split(" nº")[0] for m in mail.outbox] == ["Comprovante da compra"]


def test_comprovante_conta_o_cashback_so_quando_ganhou(shop):
    api, url = shop.client(), lambda sale: f"{A}/sales/{sale.pk}/receipt-message/"
    text = api.get(url(sell(shop))).json()["text"]
    assert "Você ganhou" not in text and "{" not in text and "\n\n\n" not in text
    setup_program(shop)
    day = timezone.localdate() + timedelta(days=60)
    assert (f"Você ganhou R$ 5,00 de cashback, válido até {day:%d/%m/%Y}. Saldo de crédito: R$ 5,00."
            in api.get(url(sell(shop))).json()["text"])


def test_comprovante_pelo_botao(shop):
    sale = sell(shop)
    api = shop.client()
    body = api.get(f"{A}/sales/{sale.pk}/receipt-message/").json()
    assert body["phone"] == "5581999990000" and "1x Perfume: R$ 100,00" in body["text"]
    assert body["channels"] == [{"id": "system", "name": "E-mail do sistema", "channel": "email"}]
    assert api.post(f"{A}/sales/{sale.pk}/send-receipt/", {}, format="json").json()[0]["status"] == "sent"
    smtp(shop, [])
    mail.outbox.clear()
    for _ in range(2):  # pelo botão pode repetir
        assert api.post(f"{A}/sales/{sale.pk}/send-receipt/", {}, format="json").json()[0]["status"] == "sent"
    assert len(mail.outbox) == 2


# ── Modelos ──────────────────────────────────────────────────────────────────

def test_modelo_da_conta_vale_no_envio_e_volta_ao_padrao(shop, other, django_capture_on_commit_callbacks):
    setup_program(shop)
    smtp(shop, ["cashback_earned"])
    api, url = shop.client(), f"{A}/message-templates/cashback_earned/"
    text = {"subject": "Oba, {cliente}!", "body": "Ganhou <x>{cashback}</x>.\n\nAté {validade}.", "footer": "Beijos, {loja}"}
    r = api.put(url, text, format="json")
    assert r.status_code == 200 and r.json()["customized"] is True
    with django_capture_on_commit_callbacks(execute=True):
        sell(shop)
    sent = mail.outbox[0]
    assert sent.subject == "Oba, Maria!" and "Ganhou <x>R$ 5,00</x>." in sent.body
    assert "&lt;x&gt;R$ 5,00&lt;/x&gt;" in sent.alternatives[0][0]  # o texto puro nunca vira marcação
    listed = {t["purpose"]: t for t in other.client().get(f"{A}/message-templates/").json()}
    assert len(listed) == 7 and not any(t["customized"] for t in listed.values())
    assert api.delete(url).json()["customized"] is False and not MessageTemplate.objects.exists()


def test_modelo_recusa_variavel_desconhecida_e_nao_avalia_atributos(shop):
    api, url = shop.client(), f"{A}/message-templates/winback/"
    assert api.put(url, {"subject": "Oi", "body": "{itens}"}, format="json").status_code == 400
    assert api.put(url, {"subject": "Oi", "body": " "}, format="json").status_code == 400
    r = api.post(f"{url}preview/", {"subject": "Oi", "body": "{cliente.__class__} {cliente}"}, format="json")
    assert r.status_code == 200 and r.json()["text"].startswith("{cliente.__class__} Maria")
    assert api.put(f"{A}/message-templates/nada/", {}, format="json").status_code == 404
    assert shop.client(shop.user("ger", "manager")).get(f"{A}/message-templates/").status_code == 403


def _preview(shop, **text):
    r = shop.client().post(f"{A}/message-templates/send_charge/preview/", {"subject": "Oi", "body": "Olá, {cliente}", **text}, format="json")
    assert r.status_code == 200, r.json()
    return r.json()["html"]


def test_email_leva_o_logo_da_empresa_ou_o_do_starrp_mesmo_sem_a_variavel(shop, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    for html in (_preview(shop), _preview(shop, html="<p>{mensagem}</p>")):
        assert html.count("/brand/logo.png") == 1 and 'class="logo"' in html
    shop.account.logo = media.store_upload(shop.account, None, png(), alt="Logo")
    shop.account.save()
    html = _preview(shop, html="<h1>Promo</h1>{mensagem}")
    assert shop.account.logo.file.url in html and "/brand/logo.png" not in html


def test_html_e_css_da_conta_valem_e_o_que_executa_sai(shop):
    html = _preview(shop, html='<div class="x" style="color:blue;behavior:url(a)" onclick="a()">{mensagem}</div><script>a()</script>'
                               '<a href="javascript:a()">j</a><form><input></form><p style="color:red">r</p>',
                    css=".x { color: red }")
    assert 'class="x"' in html and "color:red" in html and ".x { color: red }" in html and "<p>Olá, Maria</p>" in html
    for bad in ("<script", "onclick", "javascript:", "behavior", "color:blue", "<form", "<input"):  # style disfarçado sai inteiro
        assert bad not in html
    assert html.count("</style>") == 1
    assert "https://exemplo.com/pagar" in html  # o HTML esqueceu o botão: o link para pagar vai assim mesmo


def test_valor_do_cliente_nunca_vira_html(shop):
    shop.customer.name = '<img src=x onerror="a()"> {logo}'
    shop.customer.save()
    sale = sell(shop)
    _subject, _text, html = message_templates.render(shop.account, "sale_receipt", loyalty_messages.sale_values(sale),
                                                    {**message_templates.texts(shop.account.pk, "sale_receipt"), "html": "{cliente_nome}"})
    assert "<img src=x" not in html and "&lt;img src=x" in html and html.count("/brand/logo.png") == 1


def test_colar_email_pronto_separa_o_estilo_e_o_padrao_fica_vazio_no_banco(shop):
    api, url = shop.client(), f"{A}/message-templates/winback/"
    text = {"subject": "Oi", "body": "Volte"}
    saved = api.put(url, {**text, "html": "<style>.a{color:red}</style><b class='a'>{mensagem}</b>"}, format="json").json()
    assert "<style" not in saved["html"] and saved["css"] == ".a{color:red}"
    assert api.put(url, {**text, "html": "{itens}"}, format="json").status_code == 400
    assert api.put(url, {**text, "html": "", "css": ""}, format="json").json()["html"] == message_templates.HTML
    row = MessageTemplate.all_objects.get()
    assert row.html == "" and row.css == ""


def test_email_de_teste_do_modelo(shop):
    url = f"{A}/message-templates/cashback_expiring/test/"
    assert shop.client().post(url, {"to": "eu@example.com"}, format="json").status_code == 200  # e-mail do sistema
    assert mail.outbox[0].from_email.startswith(f'"{shop.account.name}" <')
    mail.outbox.clear()
    smtp(shop, [])
    assert shop.client().post(url, {"to": "eu@example.com", "subject": "Vence em {dias}"}, format="json").status_code == 200
    assert mail.outbox[0].subject == "[Teste] Vence em 7" and not OutboundMessage.all_objects.exists()


# ── Crediário ────────────────────────────────────────────────────────────────

@pytest.fixture
def finance_on(shop):
    shop.account.extra_modules = ["finance"]
    shop.account.save()


def rule(ctx, **values):
    StoreRule.all_objects.filter(pk=ctx.store.rule_id).update(**values)


def test_pagou_a_mais_abate_a_proxima_parcela(shop, finance_on):
    sale = sell(shop, "300.00", kind="installment_plan", installments=3)
    parts = list(Installment.all_objects.filter(title__sale=sale).order_by("number"))
    account = FinancialAccount.all_objects.filter(account=shop.account, deleted_at__isnull=True).first()
    api = shop.client()
    pay = {"financial_account": str(account.pk), "amount": "150"}
    assert api.post(f"{A}/finance/installments/{parts[0].pk}/settle/", pay, format="json").status_code == 422
    r = api.post(f"{A}/finance/installments/{parts[0].pk}/settle/", {**pay, "excess_to_next": True}, format="json")
    assert r.status_code == 200, r.json()
    for part in parts:
        part.refresh_from_db()
    assert [p.balance for p in parts] == [0, 50, 100] and [p.status for p in parts] == ["paid", "partial", "open"]
    assert sum(t.amount for p in parts for t in p.transactions.all()) == 150

    # Passa de tudo o que falta: só entra se virar crédito.
    more = {**pay, "amount": "200", "excess_to_next": True}
    assert api.post(f"{A}/finance/installments/{parts[1].pk}/settle/", more, format="json").status_code == 422
    r = api.post(f"{A}/finance/installments/{parts[1].pk}/settle/", {**more, "allow_excess": True}, format="json")
    assert r.status_code == 200
    from starrp.services import finance
    assert finance.party_credit(customer=shop.customer) == 50 and finance.open_receivables(shop.customer) == 0


def test_crediario_segue_a_regra_da_filial(shop):
    rule(shop, credit_first_due_days=15, credit_fine_percent=2, credit_interest_percent=1)
    sale = sell(shop, kind="installment_plan", installments=2)
    title = sale.titles.get()
    assert (title.fine_percent, title.interest_percent) == (2, 1)
    first = title.installments.order_by("number").first()
    assert first.due_date == timezone.localdate() + timedelta(days=15)


def test_bloqueia_crediario_de_quem_esta_em_atraso(shop):
    sale = sell(shop, kind="installment_plan")
    Installment.all_objects.filter(title__sale=sale).update(due_date=timezone.localdate() - timedelta(days=1))
    sell(shop, kind="installment_plan")  # regra desligada: continua vendendo
    rule(shop, credit_block_overdue=True)
    api = shop.client()
    new = api.post(f"{A}/sales/", {"customer": str(shop.customer.pk)}, format="json").json()["id"]
    api.post(f"{A}/sales/{new}/items/", {"variant": str(shop.perfume.pk), "quantity": "1"}, format="json")
    r = api.post(f"{A}/sales/{new}/checkout/", {"payments": [
        {"method": str(shop.methods["installment_plan"].pk), "amount": "100"}]}, format="json")
    assert r.status_code == 422 and r.json()["error"]["code"] == "credit_overdue"


def test_configuracoes_da_conta_gravam_credito_e_comprovante(shop):
    body = {"allow_store_credit_refund": False, "receipt_footer": "Trocas em 7 dias", "credit_fine_percent": "2.00",
            "credit_block_overdue": True}
    r = shop.client().patch(f"{A}/account/settings/", {"pdv": body}, format="json")
    assert r.status_code == 200 and body.items() <= r.json()["pdv"].items()
    sale = sell(shop)
    assert shop.client().get(f"{A}/sales/{sale.pk}/").json()["receipt"]["footer"] == "Trocas em 7 dias"


# ── Busca pelo código de barras ──────────────────────────────────────────────

EAN = "7891234567895"
GET = "starrp.services.market.sources.requests.get"


class Reply:
    def __init__(self, status, body=None, data=b""):
        self.status_code, self._body = status, body
        self.raw = mock.Mock(read=lambda *a, **k: data)

    def json(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def beauty(image="https://images.openbeautyfacts.org/images/products/1.jpg"):
    product = {"product_name": "Colônia Floral", "brands": "Natura, Outra", "quantity": "100 ml e", "image_front_url": image}

    def get(url, **kwargs):
        return Reply(200, {"product": product}) if "openbeautyfacts" in url else Reply(404)
    return get


def test_codigo_de_barras_preenche_o_cadastro_e_guarda_a_resposta(shop):
    api = shop.client()
    with mock.patch(GET, side_effect=beauty()) as http:
        body = api.get(f"{A}/catalog/products/lookup/", {"code": EAN}).json()
        api.get(f"{A}/catalog/products/lookup/", {"code": EAN})
    assert body["existing"] is None and http.call_count == 3  # as três bases juntas, e só na primeira vez
    assert body["found"]["name"] == "Colônia Floral 100 ml" and body["found"]["brand"] == "Natura"
    assert api.get(f"{A}/catalog/products/lookup/", {"code": "789"}).status_code == 422
    assert shop.client(shop.user("cx", "cashier")).get(f"{A}/catalog/products/lookup/", {"code": EAN}).status_code == 403


def test_produto_que_ja_existe_nao_consulta_fora(shop):
    shop.product(name="Já tenho", sku="JATENHO", barcode=EAN)
    with mock.patch(GET) as http:
        body = shop.client().get(f"{A}/catalog/products/lookup/", {"code": EAN}).json()
    assert body["existing"]["name"] == "Já tenho" and body["found"] is None
    http.assert_not_called()


def test_foto_so_de_host_conhecido(shop, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    from io import BytesIO

    from PIL import Image as Pillow

    out = BytesIO()
    Pillow.new("RGB", (20, 20), "red").save(out, format="JPEG")
    api, url = shop.client(), f"{A}/catalog/products/lookup-image/"
    with mock.patch(GET, side_effect=beauty("https://169.254.169.254/latest")):
        assert api.post(url, {"code": EAN}, format="json").status_code == 422

    from django.core.cache import cache
    cache.clear()

    def get(target, **kwargs):
        return Reply(200, data=out.getvalue()) if "images." in target else beauty()(target)
    with mock.patch(GET, side_effect=get):
        r = api.post(url, {"code": EAN}, format="json")
    assert r.status_code == 201 and r.json()["url"].endswith(".jpg"), r.json()
