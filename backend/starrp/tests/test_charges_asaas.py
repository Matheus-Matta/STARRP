"""Cobrança pelo Asaas: boleto da parcela a receber (com o PDF anexado ao título), cancelamento e a baixa pelo
webhook com o token do Asaas. Sem chave de idempotência no Asaas: a cobrança leva a referência e não duplica."""
import json
from decimal import Decimal
from unittest import mock

import pytest
from rest_framework.test import APIClient

from starrp.models import (
    Customer, CustomerAddress, FinancialAccount, Installment, InstallmentCharge, Integration, TitleAttachment,
)
from starrp.tests.test_charges_stripe import I, T, _Response, _title

ASAAS = "starrp.services.integrations.asaas.requests.request"
TOKEN = "token-do-webhook-asaas"
PDF = b"%PDF-1.4\n%boleto asaas\n"


class FakeAsaas:
    """Responde como a API do Asaas (sandbox) e guarda as chamadas."""

    def __init__(self, fail_payment=False):
        self.calls, self.payments, self.fail_payment = [], {}, fail_payment

    def __call__(self, method, url, headers=None, timeout=None, params=None, json=None, allow_redirects=True):
        self.calls.append((method, url, dict(params or {}), dict(json or {}), dict(headers or {})))
        if url.startswith("https://sandbox.asaas.com/b/pdf/"):
            return _Response(200, {}, content=PDF)
        path = url.split("/v3", 1)[1]
        if path == "/customers" and method == "GET":
            return _Response(200, {"data": []})
        if path == "/customers":
            return _Response(200, {"id": "cus_000001"})
        if path == "/payments" and method == "GET":
            found = [p for p in self.payments.values() if p["externalReference"] == params["externalReference"]]
            return _Response(200, {"data": found})
        if path == "/payments":
            if self.fail_payment:
                return _Response(400, {"errors": [{"description": "O CPF/CNPJ informado é inválido."}]})
            pid = f"pay_{len(self.payments) + 1}"
            self.payments[pid] = {"id": pid, "externalReference": json["externalReference"], "nossoNumero": "998877",
                                  "invoiceUrl": f"https://sandbox.asaas.com/i/{pid}",
                                  "bankSlipUrl": f"https://sandbox.asaas.com/b/pdf/{pid}"}
            return _Response(200, self.payments[pid])
        if path.startswith("/payments/") and method == "DELETE":
            return _Response(200, {"deleted": True, "id": path.split("/")[2]})
        return _Response(404, {"errors": [{"description": "não simulado"}]})


@pytest.fixture
def fin(ctx):
    ctx.account.extra_modules = ["finance"]
    ctx.account.save()
    ctx.asaas_account = FinancialAccount.all_objects.create(account=ctx.account, name="Asaas", kind="bank")
    ctx.integration = Integration.all_objects.create(
        account=ctx.account, kind="asaas", name="Asaas", is_active=True,
        fields={"environment": "sandbox", "api_key": "$aact_x", "webhook_token": TOKEN, "billing_type": "BOLETO",
                "financial_account": str(ctx.asaas_account.pk)},
        purposes=["receivable_boleto", "auto_settle"], rules={"receivable_boleto": {}, "auto_settle": {}})
    ctx.customer = Customer.all_objects.create(account=ctx.account, name="Bia Cliente", email="bia@example.com",
                                               document="12345678909")
    CustomerAddress.all_objects.create(account=ctx.account, customer=ctx.customer, street="Rua A", number="10",
                                       district="Centro", city="Curitiba", state="PR", zip_code="80000-000",
                                       is_default=True)
    return ctx


def _charge(api, part, fake):
    with mock.patch(ASAAS, fake):
        return api.post(f"{I}{part['id']}/charge/", {}, format="json")


def _webhook(fin, payload, token=TOKEN):
    return APIClient().post(f"/api/v1/public/webhooks/asaas/{fin.integration.pk}/", json.dumps(payload),
                            content_type="application/json", HTTP_ASAAS_ACCESS_TOKEN=token)


def _event(event, payment_id, value="100.00", event_id="evt_a1"):
    return {"id": event_id, "event": event,
            "payment": {"id": payment_id, "value": float(value), "netValue": float(value) - 1.99,
                        "paymentDate": "2027-01-09", "status": "RECEIVED"}}


def test_gera_boleto_no_asaas_e_anexa_o_pdf_no_titulo(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeAsaas()
    r = _charge(api, parts[0], fake)

    assert r.status_code == 200, r.json()
    charge = r.json()["charges"][0]
    assert charge["status"] == "pending" and charge["url"] == "https://sandbox.asaas.com/i/pay_1"
    assert charge["note"] == "Nosso número 998877"
    created = next(c for c in fake.calls if c[0] == "POST" and c[1].endswith("/payments"))[3]
    assert created["billingType"] == "BOLETO" and created["value"] == 100.0 and created["dueDate"] == "2027-01-10"
    customer = next(c for c in fake.calls if c[0] == "POST" and c[1].endswith("/customers"))[3]
    assert customer["cpfCnpj"] == "12345678909" and customer["postalCode"] == "80000000"
    assert customer["notificationDisabled"] is True  # "O Asaas avisa o cliente" desligado
    assert all(c[4].get("access_token") == "$aact_x" for c in fake.calls if "/v3/" in c[1])

    att = TitleAttachment.all_objects.get(pk=charge["document"])
    assert att.kind == "bill" and att.file.read() == PDF and att.name == "boleto-parcela-1-pay_1.pdf"
    event = next(e for e in api.get(f"{T}{att.title_id}/activity/").json()["events"] if e["kind"] == "charge")
    assert [a["id"] for a in event["attachments"]] == [str(att.pk)]


def test_segunda_parcela_reaproveita_o_cliente_do_asaas(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeAsaas()
    _charge(api, parts[0], fake)
    _charge(api, parts[1], fake)
    assert len([c for c in fake.calls if c[0] == "POST" and c[1].endswith("/customers")]) == 1


def test_cliente_sem_cpf_cnpj_nao_gera_e_erro_do_asaas_vai_para_a_tela(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    Customer.all_objects.filter(pk=fin.customer.pk).update(document="")
    r = _charge(api, parts[0], FakeAsaas())
    assert r.status_code == 422 and "CPF/CNPJ" in r.json()["error"]["message"]

    Customer.all_objects.filter(pk=fin.customer.pk).update(document="12345678909")
    r = _charge(api, parts[0], FakeAsaas(fail_payment=True))
    assert r.status_code == 422 and "Asaas: O CPF/CNPJ informado é inválido." in r.json()["error"]["message"]
    assert not InstallmentCharge.all_objects.filter(installment_id=parts[0]["id"]).exists()


def test_cobranca_ja_criada_no_asaas_nao_duplica(fin):
    """Reenvio da mesma cobrança (rede caiu depois do Asaas criar): acha pela referência em vez de criar outra."""
    from starrp.services import integrations

    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeAsaas()
    charge_id = _charge(api, parts[0], fake).json()["charges"][0]["id"]
    charge = InstallmentCharge.all_objects.get(pk=charge_id)
    with mock.patch(ASAAS, fake):
        again = integrations.handler(fin.integration).create_charge(charge, fin.customer)
    assert again["external_id"] == charge.external_id and len(fake.payments) == 1


def test_webhook_recebido_baixa_a_parcela_uma_vez(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    charge = InstallmentCharge.all_objects.get(pk=_charge(api, parts[0], FakeAsaas()).json()["charges"][0]["id"])

    assert _webhook(fin, _event("PAYMENT_CONFIRMED", charge.external_id, event_id="evt_1")).status_code == 200
    assert _webhook(fin, _event("PAYMENT_RECEIVED", charge.external_id, event_id="evt_2")).status_code == 200
    charge.refresh_from_db()
    part = Installment.all_objects.get(pk=parts[0]["id"])
    assert charge.status == "paid" and charge.settled and str(charge.paid_at) == "2027-01-09"
    assert part.status == "paid" and part.paid_amount == 100


def test_webhook_com_token_errado_e_recusado(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    charge = InstallmentCharge.all_objects.get(pk=_charge(api, parts[0], FakeAsaas()).json()["charges"][0]["id"])
    assert _webhook(fin, _event("PAYMENT_RECEIVED", charge.external_id), token="errado").status_code in (401, 403)
    charge.refresh_from_db()
    assert charge.status == "pending"


def test_cancela_no_asaas_e_removida_la_cancela_aqui(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeAsaas()
    first = _charge(api, parts[0], fake).json()["charges"][0]
    with mock.patch(ASAAS, fake):
        r = api.post(f"{I}{parts[0]['id']}/cancel-charge/", {"charge": first["id"]}, format="json")
    assert r.status_code == 200 and r.json()["charges"][0]["status"] == "cancelled"
    assert any(c[0] == "DELETE" and c[1].endswith(f"/payments/{InstallmentCharge.all_objects.get(pk=first['id']).external_id}")
               for c in fake.calls)

    second = InstallmentCharge.all_objects.get(pk=_charge(api, parts[1], fake).json()["charges"][0]["id"])
    assert _webhook(fin, _event("PAYMENT_DELETED", second.external_id, event_id="evt_del")).status_code == 200
    second.refresh_from_db()
    assert second.status == "cancelled"


def test_pdf_do_asaas_so_vem_do_asaas(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    charge_id = _charge(api, parts[0], FakeAsaas()).json()["charges"][0]["id"]
    InstallmentCharge.all_objects.filter(pk=charge_id).update(pdf_url="https://asaas.com.evil.io/b/pdf/x")
    TitleAttachment.all_objects.filter(charge_id=charge_id).delete()
    with mock.patch(ASAAS, FakeAsaas()):
        r = api.post(f"{I}{parts[0]['id']}/charge-document/", {"charge": charge_id}, format="json")
    assert r.status_code == 422 and r.json()["error"]["code"] == "charge_document"


R = "/api/v1/finance/titles/"


def _receivable(api, fin):
    parts = _title(api, fin.customer)
    return str(Installment.all_objects.get(pk=parts[0]["id"]).title_id), parts


def test_lista_marca_o_boleto_de_cada_conta_a_receber_e_filtra(fin):
    api = fin.client()
    title, parts = _receivable(api, fin)
    fake = FakeAsaas()
    mark = lambda: api.get(f"{R}{title}/").json()["boleto"]  # noqa: E731
    assert mark() == "missing"
    assert [r["id"] for r in api.get(R, {"kind": "receivable", "boleto": "missing"}).json()["results"]] == [title]

    _charge(api, parts[0], fake)
    assert mark() == "partial"
    with mock.patch(ASAAS, fake):
        r = api.post(f"{R}{title}/charge-all/", {}, format="json")
    assert r.status_code == 200 and r.json() == {"created": 1, "errors": []}
    assert mark() == "generated"
    assert api.get(R, {"kind": "receivable", "boleto": "missing"}).json()["results"] == []
    assert [r["id"] for r in api.get(R, {"kind": "receivable", "boleto": "generated"}).json()["results"]] == [title]
    assert TitleAttachment.all_objects.filter(title_id=title, kind="bill", deleted_at__isnull=True).count() == 2
    with mock.patch(ASAAS, fake):
        again = api.post(f"{R}{title}/charge-all/", {}, format="json")
    assert again.status_code == 409


def test_gerar_todos_mostra_o_erro_quando_nenhum_sai(fin):
    api = fin.client()
    title, _ = _receivable(api, fin)
    with mock.patch(ASAAS, FakeAsaas(fail_payment=True)):
        r = api.post(f"{R}{title}/charge-all/", {}, format="json")
    assert r.status_code == 422 and "CPF/CNPJ informado é inválido" in r.json()["error"]["message"]
    assert api.get(f"{R}{title}/").json()["boleto"] == "missing"


def test_refazer_exclui_o_boleto_e_o_pdf_e_gera_outro_vinculado(fin):
    api = fin.client()
    title, parts = _receivable(api, fin)
    fake = FakeAsaas()
    old = _charge(api, parts[0], fake).json()["charges"][0]
    with mock.patch(ASAAS, fake):
        r = api.post(f"{I}{parts[0]['id']}/recharge/", {}, format="json")

    assert r.status_code == 200, r.json()
    new, before = r.json()["charges"][0], r.json()["charges"][1]
    assert before["id"] == old["id"] and before["status"] == "cancelled"
    assert new["status"] == "pending" and new["id"] != old["id"] and new["document"]
    assert any(c[0] == "DELETE" for c in fake.calls)
    assert TitleAttachment.all_objects.get(pk=old["document"]).deleted_at is not None  # o PDF velho saiu
    live = TitleAttachment.all_objects.filter(title_id=title, kind="bill", deleted_at__isnull=True)
    assert [str(a.pk) for a in live] == [new["document"]]
    assert api.get(f"{R}{title}/").json()["boleto"] == "partial"


def test_excluir_boleto_tira_o_pdf_e_libera_para_gerar_de_novo(fin):
    api = fin.client()
    title, parts = _receivable(api, fin)
    fake = FakeAsaas()
    charge = _charge(api, parts[0], fake).json()["charges"][0]
    with mock.patch(ASAAS, fake):
        api.post(f"{I}{parts[0]['id']}/cancel-charge/", {"charge": charge["id"]}, format="json")
    assert TitleAttachment.all_objects.get(pk=charge["document"]).deleted_at is not None
    assert api.get(f"{R}{title}/").json()["boleto"] == "missing"
    assert _charge(api, parts[0], fake).status_code == 200


def test_boleto_removido_no_asaas_sai_do_titulo(fin):
    api = fin.client()
    _, parts = _receivable(api, fin)
    charge = _charge(api, parts[0], FakeAsaas()).json()["charges"][0]
    external = InstallmentCharge.all_objects.get(pk=charge["id"]).external_id
    _webhook(fin, _event("PAYMENT_DELETED", external, event_id="evt_rm"))
    assert TitleAttachment.all_objects.get(pk=charge["document"]).deleted_at is not None


def test_refazer_sem_boleto_e_conta_a_pagar(fin):
    api = fin.client()
    title, parts = _receivable(api, fin)
    with mock.patch(ASAAS, FakeAsaas()):
        assert api.post(f"{I}{parts[0]['id']}/recharge/", {}, format="json").status_code == 409
    payable = api.post(R, {"kind": "payable", "description": "Luz", "total": "50.00", "issue_date": "2026-11-05"},
                       format="json").json()
    assert payable["boleto"] is None
    assert api.post(f"{R}{payable['id']}/charge-all/", {}, format="json").status_code == 409


def test_quem_so_ve_nao_gera_nem_refaz(fin):
    api = fin.client()
    title, parts = _receivable(api, fin)
    buyer = fin.client(fin.user("compras", "comprador"))
    assert buyer.post(f"{R}{title}/charge-all/", {}, format="json").status_code == 403
    assert buyer.post(f"{I}{parts[0]['id']}/recharge/", {}, format="json").status_code == 403


def test_sem_integracao_conectada_nao_ha_marca_de_boleto(fin):
    api = fin.client()
    title, _ = _receivable(api, fin)
    assert api.get(f"{R}{title}/").json()["boleto"] == "missing"
    fin.integration.rules = {}  # ação sem regras salvas = não conectada
    fin.integration.save()
    assert api.get(f"{R}{title}/").json()["boleto"] is None
    fin.integration.rules, fin.integration.is_active = {"receivable_boleto": {}}, False
    fin.integration.save()
    assert api.get(f"{R}{title}/").json()["boleto"] is None
    assert api.get(R, {"kind": "receivable"}).json()["results"][0]["boleto"] is None


class BrokenAsaas(FakeAsaas):
    """O serviço responde fora do formato (ou estoura um erro qualquer) em alguma parcela."""

    def __init__(self, explode_on=1):
        super().__init__()
        self.explode_on, self.posts = explode_on, 0

    def __call__(self, method, url, **kw):
        if method == "POST" and url.endswith("/payments"):
            self.posts += 1
            if self.posts == self.explode_on:
                raise RuntimeError("resposta estranha do serviço")
        return super().__call__(method, url, **kw)


def test_erro_inesperado_vira_mensagem_e_nao_erro_interno(fin):
    api = fin.client()
    _, parts = _receivable(api, fin)
    r = _charge(api, parts[0], BrokenAsaas())
    assert r.status_code == 422, r.content
    assert r.json()["error"]["code"] == "charge_unexpected"
    assert "RuntimeError: resposta estranha do serviço" in r.json()["error"]["message"]
    assert not InstallmentCharge.all_objects.filter(installment_id=parts[0]["id"]).exists()


def test_gerar_todos_segue_quando_uma_parcela_falha_e_diz_qual(fin):
    api = fin.client()
    title, parts = _receivable(api, fin)
    first = BrokenAsaas(explode_on=1)
    with mock.patch(ASAAS, first):
        r = api.post(f"{R}{title}/charge-all/", {}, format="json")
    assert r.status_code == 200, r.content
    assert r.json()["created"] == 1 and r.json()["errors"][0]["number"] == 1
    assert "RuntimeError" in r.json()["errors"][0]["message"]
    second = BrokenAsaas(explode_on=99)
    second.payments = first.payments  # o mesmo Asaas: o que já foi criado lá continua lá
    with mock.patch(ASAAS, second):  # tenta de novo: a 1 sai, sem duplicar a 2
        again = api.post(f"{R}{title}/charge-all/", {}, format="json")
    assert again.json() == {"created": 1, "errors": []}
    assert api.get(f"{R}{title}/").json()["boleto"] == "generated"


def test_nenhum_boleto_gerado_lista_o_motivo_de_cada_parcela(fin):
    api = fin.client()
    title, _ = _receivable(api, fin)
    with mock.patch(ASAAS, FakeAsaas(fail_payment=True)):
        r = api.post(f"{R}{title}/charge-all/", {}, format="json")
    message = r.json()["error"]["message"]
    assert r.status_code == 422 and "parcela 1:" in message and "parcela 2:" in message


def test_asaas_criou_mas_a_resposta_se_perdeu_nao_duplica_na_nova_tentativa(fin):
    class LostAnswer(FakeAsaas):
        lose = True

        def __call__(self, method, url, **kw):
            response = super().__call__(method, url, **kw)
            if method == "POST" and url.endswith("/payments") and self.lose:
                self.lose = False
                raise ConnectionResetError("conexão caiu depois de criar")
            return response

    api = fin.client()
    _, parts = _receivable(api, fin)
    fake = LostAnswer()
    assert _charge(api, parts[0], fake).status_code == 422  # a tela recebe o motivo
    again = _charge(api, parts[0], fake)
    assert again.status_code == 200, again.content
    assert len(fake.payments) == 1  # o boleto criado na 1ª tentativa foi reaproveitado
    assert again.json()["charges"][0]["status"] == "pending"


def test_cliente_guardado_que_nao_vale_mais_e_refeito_pelo_cpf(fin):
    """Produção: a cobrança antiga guardou o cliente do sandbox (ou ele foi apagado no Asaas). O Asaas responde
    "Customer inválido" e o boleto sai mesmo assim, com o cliente achado/criado de novo pelo CPF/CNPJ."""
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeAsaas()
    _charge(api, parts[0], fake)
    InstallmentCharge.all_objects.update(customer_ref="cus_do_sandbox")
    original = fake.__call__

    def strict(method, url, **kwargs):
        body = kwargs.get("json") or {}
        if url.endswith("/payments") and method == "POST" and body.get("customer") != "cus_000001":
            return _Response(400, {"errors": [{"code": "invalid_customer",
                                               "description": "Customer inválido ou não informado."}]})
        return original(method, url, **kwargs)

    r = _charge(api, parts[1], strict)

    assert r.status_code == 200, r.json()
    charge = InstallmentCharge.all_objects.get(installment_id=parts[1]["id"])
    assert charge.customer_ref == "cus_000001" and charge.external_id


def test_boleto_leva_multa_e_juros_do_titulo_e_baixa_separa_o_atraso(fin):
    """A multa e os juros do título vão para a cobrança no Asaas; pago com atraso, o que veio a mais entra como multa
    e juros da parcela (não como crédito do cliente)."""
    from starrp.models import FinancialTitle

    api = fin.client()
    parts = _title(api, fin.customer)
    FinancialTitle.all_objects.filter(installments__pk=parts[0]["id"]).update(fine_percent=2, interest_percent="1.5")
    fake = FakeAsaas()
    charge = InstallmentCharge.all_objects.get(pk=_charge(api, parts[0], fake).json()["charges"][0]["id"])
    created = next(c for c in fake.calls if c[0] == "POST" and c[1].endswith("/payments"))[3]
    assert created["fine"] == {"value": 2.0, "type": "PERCENTAGE"} and created["interest"] == {"value": 1.5}

    late = _event("PAYMENT_RECEIVED", charge.external_id, value="102.50")
    late["payment"]["originalValue"] = 100.0
    assert _webhook(fin, late).status_code == 200
    part = Installment.all_objects.get(pk=parts[0]["id"])
    assert part.status == "paid" and part.paid_amount == Decimal("102.50")
    assert part.fine == Decimal("2.00") and part.interest == Decimal("0.50")


def test_titulo_sem_multa_nao_manda_encargos(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeAsaas()
    _charge(api, parts[0], fake)
    created = next(c for c in fake.calls if c[0] == "POST" and c[1].endswith("/payments"))[3]
    assert "fine" not in created and "interest" not in created
