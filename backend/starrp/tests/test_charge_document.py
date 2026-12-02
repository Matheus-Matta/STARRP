"""O boleto/fatura gerado pela integração entra como anexo "Boleto" da parcela, para achar no título a receber.
O PDF só é buscado no próprio serviço; falhar no download não desfaz a cobrança (fica o "Anexar PDF")."""
from unittest import mock

import pytest

from starrp.models import AuditLog, CustomerAddress, InstallmentCharge, TitleAttachment
from starrp.services import charges
from starrp.tests.test_charges_stripe import FakeStripe, I, T, _Response, _title, setup_stripe

STRIPE = "starrp.services.integrations.stripe.requests.request"


@pytest.fixture
def fin(ctx):
    return setup_stripe(ctx)


def _charge(api, part, fake=None):
    with mock.patch(STRIPE, fake or FakeStripe()):
        return api.post(f"{I}{part['id']}/charge/", {}, format="json")


def test_gerar_cobranca_anexa_o_pdf_do_boleto_na_parcela(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    r = _charge(api, parts[0])

    assert r.status_code == 200, r.json()
    charge = r.json()["charges"][0]
    att = TitleAttachment.all_objects.get(pk=charge["document"])
    assert att.kind == "bill" and att.installment_id is not None and str(att.charge_id) == charge["id"]
    assert att.file.read() == FakeStripe.PDF and att.name.startswith("fatura-parcela-1-")
    title_id = att.title_id
    activity = api.get(f"{T}{title_id}/activity/").json()
    event = next(e for e in activity["events"] if e["kind"] == "charge")
    assert [a["id"] for a in event["attachments"]] == [str(att.pk)]
    assert not [e for e in activity["events"] if e["kind"] == "attachment"]  # vai dentro da cobrança
    assert api.get(f"{T}{title_id}/attachments/{att.pk}/").status_code == 200
    assert AuditLog.all_objects.filter(object_id=title_id, reason__startswith="Anexo incluído: fatura").exists()


def test_falha_no_pdf_nao_desfaz_a_cobranca_e_anexar_tenta_de_novo(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    r = _charge(api, parts[0], FakeStripe(pdf=_Response(500, {})))

    assert r.status_code == 200, r.json()
    charge = r.json()["charges"][0]
    assert charge["status"] == "pending" and charge["document"] is None and "Anexar PDF" in charge["note"]
    with mock.patch(STRIPE, FakeStripe()):
        again = api.post(f"{I}{parts[0]['id']}/charge-document/", {"charge": charge["id"]}, format="json")
        twice = api.post(f"{I}{parts[0]['id']}/charge-document/", {"charge": charge["id"]}, format="json")
    assert again.status_code == 200, again.json()
    assert again.json()["charges"][0]["document"] and again.json()["charges"][0]["note"] == ""
    assert twice.json()["charges"][0]["document"] == again.json()["charges"][0]["document"]  # não duplica
    assert TitleAttachment.all_objects.filter(charge_id=charge["id"]).count() == 1


@pytest.mark.parametrize("where", ["https://evil.example.com/fatura.pdf", "http://pay.stripe.com/invoice/x/pdf",
                                   "https://stripe.com.evil.io/x.pdf"])
def test_pdf_so_vem_do_stripe(fin, where):
    api = fin.client()
    parts = _title(api, fin.customer)
    charge_id = _charge(api, parts[0], FakeStripe(pdf=_Response(500, {}))).json()["charges"][0]["id"]
    InstallmentCharge.all_objects.filter(pk=charge_id).update(pdf_url=where)
    fake = FakeStripe()
    with mock.patch(STRIPE, fake):
        r = api.post(f"{I}{parts[0]['id']}/charge-document/", {"charge": charge_id}, format="json")
    assert r.status_code == 422 and r.json()["error"]["code"] == "charge_document"
    assert not any(c[1] == where for c in fake.calls)  # nem chegou a chamar


def test_redirecionamento_para_fora_do_stripe_e_recusado(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeStripe(pdf=_Response(302, {}, headers={"Location": "http://169.254.169.254/latest/meta-data"}))
    charge = _charge(api, parts[0], fake).json()["charges"][0]
    assert charge["document"] is None and not any("169.254" in str(c[1]) for c in fake.calls)


def test_conteudo_que_nao_e_pdf_nao_entra(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeStripe(pdf=_Response(200, {}, content=b"<html>login</html>"))
    charge = _charge(api, parts[0], fake).json()["charges"][0]
    assert charge["document"] is None
    assert not TitleAttachment.all_objects.filter(charge_id=charge["id"]).exists()


def test_quem_so_ve_nao_anexa(fin):
    api = fin.client()
    parts = _title(api, fin.customer)
    charge = _charge(api, parts[0], FakeStripe(pdf=_Response(500, {}))).json()["charges"][0]
    buyer = fin.client(fin.user("compras", "comprador"))
    r = buyer.post(f"{I}{parts[0]['id']}/charge-document/", {"charge": charge["id"]}, format="json")
    assert r.status_code == 403


def test_servico_sem_pdf_nao_anexa(fin):
    row = InstallmentCharge(pdf_url="")
    assert charges._attach_document(row, None) is None


def _boleto_only(fin, address=True):
    fin.integration.fields = {**fin.integration.fields, "payment_methods": "boleto"}
    fin.integration.save()
    fin.customer.document = "123.456.789-09"
    fin.customer.save()
    if address:
        CustomerAddress.all_objects.create(account=fin.account, customer=fin.customer, street="Rua A", number="10",
                                           city="Curitiba", state="PR", zip_code="80000-000", is_default=True)


def test_stripe_so_boleto_gera_o_boleto_e_anexa_ele(fin):
    _boleto_only(fin)
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeStripe()
    charge = _charge(api, parts[0], fake).json()["charges"][0]

    confirm = next(c for c in fake.calls if str(c[1]).endswith("/confirm"))[2]
    assert confirm["payment_method_data[type]"] == "boleto"
    assert confirm["payment_method_data[boleto][tax_id]"] == "12345678909"
    assert confirm["payment_method_data[billing_details][address][postal_code]"] == "80000000"
    assert charge["pdf_url"].startswith("https://payments.stripe.com/boleto/")
    assert charge["note"].startswith("Boleto 23790.")
    assert TitleAttachment.all_objects.get(pk=charge["document"]).name.startswith("boleto-parcela-1-")


def test_stripe_so_boleto_sem_endereco_anexa_a_fatura(fin):
    _boleto_only(fin, address=False)
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeStripe()
    charge = _charge(api, parts[0], fake).json()["charges"][0]
    assert not any(str(c[1]).endswith("/confirm") for c in fake.calls)
    assert "falta endereço" in charge["note"]
    assert TitleAttachment.all_objects.get(pk=charge["document"]).name.startswith("fatura-parcela-1-")


def test_stripe_recusa_o_boleto_e_a_cobranca_continua_com_a_fatura(fin):
    _boleto_only(fin)
    api = fin.client()
    parts = _title(api, fin.customer)
    r = _charge(api, parts[0], FakeStripe(fail="boleto"))
    assert r.status_code == 200, r.json()
    charge = r.json()["charges"][0]
    assert charge["status"] == "pending" and "tax_id inválido" in charge["note"] and charge["document"]
