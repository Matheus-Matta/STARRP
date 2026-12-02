"""Cobrança das parcelas a receber pelo Stripe: fatura com boleto/cartão, cancelamento e baixa automática pelo
webhook assinado (o valor vem do evento assinado, nunca da tela; o mesmo pagamento não baixa duas vezes)."""
import hashlib
import hmac
import json
import time
from decimal import Decimal
from unittest import mock

import pytest
from rest_framework.test import APIClient

from starrp.models import (
    Customer, FinancialAccount, FinancialTransaction, Installment, InstallmentCharge, Integration, IntegrationWebhookEvent,
)

T = "/api/v1/finance/titles/"
I = "/api/v1/finance/installments/"
SECRET = "whsec_teste_com_bastante_entropia_123456"


class _Response:
    def __init__(self, status, body, content=b"", headers=None):
        self.status_code, self._body, self.ok = status, body, 200 <= status < 300
        self.content, self.headers = content, headers or {}

    def json(self):
        return self._body


class FakeStripe:
    """Responde como a API do Stripe e guarda as chamadas."""

    PDF = b"%PDF-1.4\n%fatura stripe\n"

    def __init__(self, fail=None, pdf=None):
        self.calls, self.fail = [], fail
        #: Como responde o PDF: None = redireciona para files.stripe.com e entrega; ou um _Response.
        self.pdf = pdf

    def __call__(self, method, url, auth=None, data=None, headers=None, timeout=None, allow_redirects=True):
        if url.startswith("https://pay.stripe.com/invoice/"):
            self.calls.append((method, url, {}, {}))
            return self.pdf or _Response(302, {}, headers={"Location": "https://files.stripe.com/links/fatura.pdf"})
        if url.startswith("https://payments.stripe.com/boleto/"):
            self.calls.append((method, url, {}, {}))
            return _Response(200, {}, content=self.PDF)
        if url.startswith("https://files.stripe.com/"):
            self.calls.append((method, url, {}, {}))
            return _Response(200, {}, content=self.PDF)
        path = url.split("/v1", 1)[1]
        self.calls.append((method, path, dict(data or {}), dict(headers or {})))
        if self.fail and path.startswith(self.fail):
            return _Response(400, {"error": {"message": "boleto não está ativo nesta conta"}})
        if path == "/customers":
            return _Response(200, {"id": "cus_1"})
        if path == "/invoices":
            return _Response(200, {"id": f"in_{len(self.calls)}", "object": "invoice"})
        if path == "/invoiceitems":
            return _Response(200, {"id": "ii_1"})
        if path.endswith("/finalize"):
            invoice = path.split("/")[2]
            return _Response(200, {"id": invoice, "hosted_invoice_url": f"https://invoice.stripe.com/i/{invoice}",
                                   "invoice_pdf": f"https://pay.stripe.com/invoice/{invoice}/pdf",
                                   "payment_intent": f"pi_{invoice}"})
        if path.startswith("/payment_intents/") and path.endswith("/confirm"):
            if self.fail and "boleto".startswith(self.fail):
                return _Response(400, {"error": {"message": "tax_id inválido"}})
            return _Response(200, {"id": path.split("/")[2], "status": "requires_action", "next_action": {
                "type": "boleto_display_details", "boleto_display_details": {
                    "number": "23790.00009 01234.567890 12345.678901 1 99990000010000",
                    "pdf": "https://payments.stripe.com/boleto/voucher/test_1/pdf"}}})
        if path.endswith("/void"):
            return _Response(200, {"id": path.split("/")[2], "status": "void"})
        return _Response(404, {"error": {"message": "não simulado"}})


@pytest.fixture
def fin(ctx):
    return setup_stripe(ctx)


def setup_stripe(ctx):
    """Conta com o financeiro, a integração Stripe (regras salvas, tudo livre) e um cliente."""
    ctx.account.extra_modules = ["finance"]
    ctx.account.save()
    ctx.bank = FinancialAccount.all_objects.get(account=ctx.account, name="Banco principal")
    ctx.stripe_account = FinancialAccount.all_objects.create(account=ctx.account, name="Stripe", kind="bank")
    ctx.integration = Integration.all_objects.create(
        account=ctx.account, kind="stripe", name="Stripe", is_active=True,
        fields={"secret_key": "sk_test_x", "webhook_secret": SECRET, "payment_methods": "boleto_card",
                "financial_account": str(ctx.stripe_account.pk)},
        purposes=["receivable_boleto", "auto_settle"], rules={"receivable_boleto": {}, "auto_settle": {}})
    ctx.customer = Customer.all_objects.create(account=ctx.account, name="Ana Cliente", email="ana@example.com")
    return ctx


def _title(api, customer, kind="receivable", count=2):
    body = {"kind": kind, "description": "Mensalidade", "total": "200.00", "issue_date": "2026-11-05",
            "payment_mode": "installments", "installment_count": count, "first_due": "2027-01-10"}
    if customer:
        body["customer" if kind == "receivable" else "supplier"] = str(customer.pk)
    r = api.post(T, body, format="json")
    assert r.status_code == 201, r.json()
    return r.json()["installments"]


def _signed(payload, secret=SECRET, stamp=None):
    raw = json.dumps(payload).encode()
    stamp = int(stamp or time.time())
    sig = hmac.new(secret.encode(), f"{stamp}.".encode() + raw, hashlib.sha256).hexdigest()
    return raw, {"HTTP_STRIPE_SIGNATURE": f"t={stamp},v1={sig}"}


def _paid(invoice, amount_cents, event_id="evt_1"):
    return {"id": event_id, "type": "invoice.paid", "created": int(time.time()),
            "data": {"object": {"id": invoice, "object": "invoice", "amount_paid": amount_cents,
                                "status_transitions": {"paid_at": int(time.time())}}}}


def _webhook(fin, payload, **kw):
    raw, headers = _signed(payload, **kw)
    return APIClient().post(f"/api/v1/public/webhooks/stripe/{fin.integration.pk}/", raw,
                            content_type="application/json", **headers)


def test_stripe_aparece_como_tipo_que_gera_cobranca(fin):
    types = {t["key"]: t for t in fin.client().get("/api/v1/integrations/types/").json()}
    assert types["stripe"]["charges"] is True and types["asaas"]["charges"] is True
    assert {f["name"] for f in types["stripe"]["fields"]} >= {"secret_key", "webhook_secret", "financial_account"}
    options = fin.client().get(f"{I}charge-options/").json()
    assert [o["name"] for o in options] == ["Stripe"]


def test_gera_fatura_com_boleto_e_cartao_e_guarda_o_link(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeStripe()
    with mock.patch("starrp.services.integrations.stripe.requests.request", fake):
        r = api.post(f"{I}{parts[0]['id']}/charge/", {}, format="json")
        again = api.post(f"{I}{parts[0]['id']}/charge/", {}, format="json")

    assert r.status_code == 200, r.json()
    charge = r.json()["charges"][0]
    assert charge["status"] == "pending" and charge["amount"] == "100.00"
    assert charge["url"].startswith("https://invoice.stripe.com/i/in_")
    invoice = next(c for c in fake.calls if c[1] == "/invoices")[2]
    assert invoice["collection_method"] == "send_invoice" and invoice["currency"] == "brl"
    assert invoice["payment_settings[payment_method_types][0]"] == "boleto"
    assert invoice["payment_settings[payment_method_types][1]"] == "card"
    item = next(c for c in fake.calls if c[1] == "/invoiceitems")[2]
    assert item["amount"] == 10000
    assert all(c[3].get("Idempotency-Key") for c in fake.calls if c[0] == "POST")  # clique repetido não cria duas faturas
    assert again.status_code == 409 and again.json()["error"]["code"] == "charge_exists"


def test_segunda_cobranca_do_mesmo_cliente_reaproveita_o_cliente_do_stripe(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeStripe()
    with mock.patch("starrp.services.integrations.stripe.requests.request", fake):
        api.post(f"{I}{parts[0]['id']}/charge/", {}, format="json")
        api.post(f"{I}{parts[1]['id']}/charge/", {}, format="json")
    assert [c[1] for c in fake.calls].count("/customers") == 1


def test_erro_do_stripe_vai_para_a_tela_e_nao_deixa_cobranca(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    with mock.patch("starrp.services.integrations.stripe.requests.request", FakeStripe(fail="/invoiceitems")):
        r = api.post(f"{I}{parts[0]['id']}/charge/", {}, format="json")
    assert r.status_code == 422 and "boleto não está ativo" in r.json()["error"]["message"]
    assert not InstallmentCharge.all_objects.filter(installment_id=parts[0]["id"]).exists()


def test_recusa_a_pagar_sem_cliente_e_sem_integracao(fin):
    api = fin.client()
    payable = _title(api, None, kind="payable")
    no_customer = _title(api, None)
    with mock.patch("starrp.services.integrations.stripe.requests.request", FakeStripe()):
        assert api.post(f"{I}{payable[0]['id']}/charge/", {}, format="json").status_code == 409
        r = api.post(f"{I}{no_customer[0]['id']}/charge/", {}, format="json")
        assert r.status_code == 422 and r.json()["error"]["code"] == "charge_customer"
        fin.integration.is_active = False
        fin.integration.save()
        parts = _title(api, fin.customer)
        r = api.post(f"{I}{parts[0]['id']}/charge/", {}, format="json")
        assert r.status_code == 422 and r.json()["error"]["code"] == "charge_integration"


def test_cancela_no_stripe_e_permite_gerar_de_novo(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeStripe()
    with mock.patch("starrp.services.integrations.stripe.requests.request", fake):
        charge = api.post(f"{I}{parts[0]['id']}/charge/", {}, format="json").json()["charges"][0]
        r = api.post(f"{I}{parts[0]['id']}/cancel-charge/", {"charge": charge["id"]}, format="json")
        assert r.status_code == 200 and r.json()["charges"][0]["status"] == "cancelled"
        assert any(c[1].endswith("/void") for c in fake.calls)
        again = api.post(f"{I}{parts[0]['id']}/charge/", {}, format="json")
    assert again.status_code == 200 and [c["status"] for c in again.json()["charges"]] == ["pending", "cancelled"]


def test_webhook_pago_baixa_a_parcela_uma_vez_so(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    with mock.patch("starrp.services.integrations.stripe.requests.request", FakeStripe()):
        api.post(f"{I}{parts[0]['id']}/charge/", {}, format="json")
    charge = InstallmentCharge.all_objects.get(installment_id=parts[0]["id"])

    first = _webhook(fin, _paid(charge.external_id, 10000))
    repeated = _webhook(fin, _paid(charge.external_id, 10000))  # mesmo evento reenviado
    other_id = _webhook(fin, _paid(charge.external_id, 10000, event_id="evt_2"))  # outro evento, mesma fatura

    assert first.status_code == 200, first.json()
    assert repeated.json()["duplicate"] is True and other_id.status_code == 200
    part = Installment.all_objects.get(pk=parts[0]["id"])
    charge.refresh_from_db()
    assert part.status == "paid" and part.paid_amount == Decimal("100.00")
    assert charge.status == "paid" and charge.settled
    txs = FinancialTransaction.all_objects.filter(installment=part)
    assert [(t.financial_account_id, t.amount) for t in txs] == [(fin.stripe_account.pk, Decimal("100.00"))]
    assert IntegrationWebhookEvent.objects.get(provider_event_id="evt_1").status == "processed"


def test_webhook_sem_baixa_automatica_so_marca_paga(fin):
    fin.integration.purposes = ["receivable_boleto"]
    fin.integration.save()
    api = fin.client()
    parts = _title(api, fin.customer)
    with mock.patch("starrp.services.integrations.stripe.requests.request", FakeStripe()):
        api.post(f"{I}{parts[0]['id']}/charge/", {}, format="json")
    charge = InstallmentCharge.all_objects.get(installment_id=parts[0]["id"])
    assert _webhook(fin, _paid(charge.external_id, 10000)).status_code == 200
    charge.refresh_from_db()
    assert charge.status == "paid" and not charge.settled and "manualmente" in charge.note
    assert Installment.all_objects.get(pk=parts[0]["id"]).status == "open"


def test_webhook_assinatura_errada_ou_velha_e_recusado(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    with mock.patch("starrp.services.integrations.stripe.requests.request", FakeStripe()):
        api.post(f"{I}{parts[0]['id']}/charge/", {}, format="json")
    charge = InstallmentCharge.all_objects.get(installment_id=parts[0]["id"])

    assert _webhook(fin, _paid(charge.external_id, 10000), secret="whsec_outro").status_code == 401
    assert _webhook(fin, _paid(charge.external_id, 10000), stamp=time.time() - 3600).status_code == 401
    assert Installment.all_objects.get(pk=parts[0]["id"]).status == "open"
    assert not IntegrationWebhookEvent.objects.filter(integration=fin.integration).exists()


def test_fatura_cancelada_no_stripe_cancela_a_cobranca(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    with mock.patch("starrp.services.integrations.stripe.requests.request", FakeStripe()):
        api.post(f"{I}{parts[0]['id']}/charge/", {}, format="json")
    charge = InstallmentCharge.all_objects.get(installment_id=parts[0]["id"])
    voided = {"id": "evt_v", "type": "invoice.voided",
              "data": {"object": {"id": charge.external_id, "object": "invoice"}}}
    assert _webhook(fin, voided).status_code == 200
    charge.refresh_from_db()
    assert charge.status == "cancelled"


def test_quem_so_ve_o_financeiro_nao_gera_cobranca(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    viewer = fin.client(fin.user("compras", "comprador"))  # vê o financeiro, não altera
    with mock.patch("starrp.services.integrations.stripe.requests.request", FakeStripe()):
        assert viewer.post(f"{I}{parts[0]['id']}/charge/", {}, format="json").status_code == 403
