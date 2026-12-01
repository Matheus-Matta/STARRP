"""Regras das ações das integrações: tudo livre por padrão, mas a ação só funciona depois que as regras dela são
salvas; com regras (filial, valor, cliente...), a integração só age no que cumpre os requisitos e a cobrança vai
para a integração cujas regras aceitam o título."""
from unittest import mock

import pytest

from starrp.models import Installment, InstallmentCharge, Integration
from starrp.services.provisioning import create_store
from starrp.tests.conftest import Ctx
from starrp.tests.test_charges_stripe import FakeStripe, I, _paid, _title, _webhook, setup_stripe

R = "/api/v1/integrations/"
STRIPE = "starrp.services.integrations.stripe.requests.request"


@pytest.fixture
def fin(ctx):
    return setup_stripe(ctx)


def _rules(api, integration, rules):
    return api.post(f"{R}{integration.pk}/rules/", {"rules": rules}, format="json")


def _charge(api, part, **body):
    with mock.patch(STRIPE, FakeStripe()):
        return api.post(f"{I}{part['id']}/charge/", body, format="json")


def test_tipos_trazem_as_regras_de_cada_acao(fin):
    types = {t["key"]: t for t in fin.client().get(f"{R}types/").json()}
    purposes = {p["key"]: p for p in types["stripe"]["purposes"]}
    keys = {r["key"] for r in purposes["receivable_boleto"]["rules"]}
    assert {"stores", "min_amount", "max_amount", "require_customer", "require_document", "title_tags"} <= keys
    shopify = {p["key"]: {r["key"] for r in p["rules"]} for p in types["shopify"]["purposes"]}
    assert shopify["sync_stock"] == {"stores", "product_categories"}
    assert all(p["rules"] for t in types.values() for p in t["purposes"])  # toda ação tem regras


def test_acao_sem_regras_salvas_nao_funciona_ate_salvar(fin):
    fin.integration.rules = {}
    fin.integration.save()
    api = fin.client()
    data = api.get(f"{R}{fin.integration.pk}/").json()
    assert data["rules_pending"] == ["receivable_boleto", "auto_settle"]
    parts = _title(api, fin.customer)
    assert api.get(f"{I}charge-options/").json()[0]["pending"] is True

    r = _charge(api, parts[0])
    assert r.status_code == 422 and r.json()["error"]["code"] == "charge_rules"
    assert "regras ainda não configuradas" in r.json()["error"]["message"]

    saved = _rules(api, fin.integration, {"receivable_boleto": {}})  # padrão: tudo livre
    assert saved.status_code == 200, saved.json()
    assert saved.json()["rules_pending"] == ["auto_settle"]
    assert saved.json()["rules"]["receivable_boleto"]["stores"] == []
    assert _charge(api, parts[0]).status_code == 200


def test_regras_recusam_filial_valor_e_cliente_sem_documento(fin):
    api = fin.client()
    other = create_store(fin.account, "Filial Norte")
    parts = _title(api, fin.customer)  # parcelas de 100,00 na loja do contexto, cliente sem CPF/CNPJ

    _rules(api, fin.integration, {"receivable_boleto": {"stores": [str(other.pk)]}})
    r = _charge(api, parts[0])
    assert r.status_code == 422 and "filial fora das escolhidas" in r.json()["error"]["message"]

    _rules(api, fin.integration, {"receivable_boleto": {"min_amount": "150", "require_document": True}})
    message = _charge(api, parts[0]).json()["error"]["message"]
    assert "abaixo do mínimo" in message and "sem CPF/CNPJ" in message

    fin.customer.document = "12345678909"
    fin.customer.save()
    _rules(api, fin.integration, {"receivable_boleto": {"stores": [str(fin.store.pk)], "max_amount": "100",
                                                        "require_document": True, "person_types": ["F"]}})
    assert _charge(api, parts[0]).status_code == 200
    assert not InstallmentCharge.all_objects.filter(installment_id=parts[1]["id"]).exists()


def test_cobranca_vai_para_a_integracao_cujas_regras_aceitam_a_filial(fin):
    api = fin.client()
    north = create_store(fin.account, "Filial Norte")
    other = Integration.all_objects.create(
        account=fin.account, kind="stripe", name="Stripe Norte", is_active=True,
        fields={**fin.integration.fields}, purposes=["receivable_boleto"])
    _rules(api, fin.integration, {"receivable_boleto": {"stores": [str(fin.store.pk)]}})
    _rules(api, other, {"receivable_boleto": {"stores": [str(north.pk)]}})

    here = _title(api, fin.customer)
    north_api = fin.client(store=north)
    there = _title(north_api, fin.customer)
    assert _charge(api, here[0]).json()["charges"][0]["integration"] == str(fin.integration.pk)
    assert _charge(north_api, there[0]).json()["charges"][0]["integration"] == str(other.pk)
    # Escolher à mão uma integração cujas regras não aceitam a parcela também é recusado.
    r = _charge(api, here[1], integration=str(other.pk))
    assert r.status_code == 422 and r.json()["error"]["code"] == "charge_rules"


def test_regra_da_baixa_automatica_so_marca_paga(fin):
    api = fin.client()
    _rules(api, fin.integration, {"auto_settle": {"max_amount": "50"}})
    parts = _title(api, fin.customer)
    _charge(api, parts[0])
    charge = InstallmentCharge.all_objects.get(installment_id=parts[0]["id"])

    assert _webhook(fin, _paid(charge.external_id, 10000)).status_code == 200
    charge.refresh_from_db()
    assert charge.status == "paid" and not charge.settled and "acima do máximo" in charge.note
    assert Installment.all_objects.get(pk=parts[0]["id"]).status == "open"


@pytest.mark.parametrize(("rules", "field"), [
    ({"inventada": {}}, "inventada"),
    ({"receivable_boleto": {"min_amount": "abc"}}, "receivable_boleto.min_amount"),
    ({"receivable_boleto": {"min_amount": "100", "max_amount": "10"}}, "receivable_boleto.max_amount"),
    ({"receivable_boleto": {"person_types": ["X"]}}, "receivable_boleto.person_types"),
    ({"receivable_boleto": {"stores": ["nao-e-id"]}}, "receivable_boleto.stores"),
])
def test_valores_invalidos_sao_recusados(fin, rules, field):
    before = dict(fin.integration.rules)
    r = _rules(fin.client(), fin.integration, rules)
    assert r.status_code == 400 and field in str(r.json())
    fin.integration.refresh_from_db()
    assert fin.integration.rules == before


def test_filial_de_outra_conta_nao_entra_e_patch_nao_troca_regras(fin):
    outsider = Ctx("Outra loja")
    api = fin.client()
    r = _rules(api, fin.integration, {"receivable_boleto": {"stores": [str(outsider.store.pk)]}})
    assert r.status_code == 400
    api.patch(f"{R}{fin.integration.pk}/", {"rules": {}}, format="json")
    fin.integration.refresh_from_db()
    assert fin.integration.rules == {"receivable_boleto": {}, "auto_settle": {}}


def test_so_o_administrador_salva_regras(fin):
    finance = fin.client(fin.user("fin", "financeiro"))
    assert _rules(finance, fin.integration, {"receivable_boleto": {}}).status_code == 403
