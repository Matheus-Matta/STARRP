"""Formulários do site (POST /api/v1/public/leads/): mesma chave pública e mesma lista de domínios dos planos.
Chave errada, domínio de fora ou pedido sem domínio não grava nada; robô e envio repetido não viram lixo."""
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from starrp.models import Notification, Plan, PublicApiKey, PublicLead

URL = "/api/v1/public/leads/"
SITE = "https://www.starrp.com.br"


@pytest.fixture
def key(db):
    Plan.objects.create(code="profissional", name="Profissional", monthly_price=Decimal("249.90"))
    Plan.objects.create(code="interno", name="Interno", monthly_price=Decimal("0"), is_public=False)
    return PublicApiKey.objects.create(name="Landing", allowed_origins=f"{SITE}\nhttps://starrp.com.br")


def _post(key, data, origin=SITE, **headers):
    if origin:
        headers["HTTP_ORIGIN"] = origin
    return APIClient().post(URL, data, format="json", HTTP_X_PUBLIC_KEY=getattr(key, "token", key), **headers)


LEAD = {"name": "Maria Lima", "email": "maria@loja.com.br", "phone": "(11) 99999-0000", "form": "demonstracao",
        "plan": "profissional", "message": "Quero ver o PDV", "consent": True, "page_url": f"{SITE}/precos",
        "utm_source": "google", "extra": {"lojas": 2, "segmento": "moda"}}


def test_lead_do_dominio_da_chave_grava_e_avisa_a_conta_master(key, ctx):
    ctx.account.is_master = True
    ctx.account.save()
    r = _post(key, LEAD)
    assert r.status_code == 201 and r.json() == {"ok": True}
    assert r["Access-Control-Allow-Origin"] == SITE
    lead = PublicLead.objects.get()
    assert (lead.site, lead.kind, lead.form, lead.plan.code) == (key, "lead", "demonstracao", "profissional")
    assert lead.extra == {"lojas": 2, "segmento": "moda"} and lead.consent and lead.origin == SITE
    assert Notification.all_objects.filter(account=ctx.account, title="Novo lead pelo site: Maria Lima").exists()


def test_inscricao_so_com_nome_e_email(key):
    r = _post(key, {"kind": "signup", "form": "newsletter", "name": "João", "email": "joao@x.com"})
    assert r.status_code == 201
    assert PublicLead.objects.get().kind == "signup"


@pytest.mark.parametrize("origin,headers", [
    ("https://golpe.com", {}),                                        # domínio de fora
    ("", {}),                                                         # não disse de onde vem
    ("", {"HTTP_REFERER": "https://golpe.com/?https://starrp.com.br"}),  # Referer de fora
    ("null", {}),                                                     # página local / iframe isolado
])
def test_dominio_fora_da_lista_nao_grava(key, origin, headers):
    r = _post(key, LEAD, origin=origin, **headers)
    assert r.status_code == 403 and "Access-Control-Allow-Origin" not in r
    assert not PublicLead.objects.exists()


def test_referer_do_dominio_vale_quando_nao_ha_origin(key):
    assert _post(key, LEAD, origin="", HTTP_REFERER=f"{SITE}/contato").status_code == 201


def test_chave_errada_ou_desligada_nao_grava(key):
    assert _post("pk_errada", LEAD).status_code == 403
    key.is_active = False
    key.save()
    assert _post(key, LEAD).status_code == 403
    assert not PublicLead.objects.exists()


def test_chave_de_outro_site_nao_serve_para_este_dominio(key):
    other = PublicApiKey.objects.create(name="Outro", allowed_origins="https://outro.com.br")
    assert _post(other, LEAD).status_code == 403  # o domínio é da outra chave
    assert not PublicLead.objects.exists()


@pytest.mark.parametrize("change,field", [
    ({"name": ""}, "name"),
    ({"email": "", "phone": ""}, "email"),
    ({"email": "nao-e-email"}, "email"),
    ({"phone": "abc"}, "phone"),
    ({"plan": "interno"}, "plan"),                       # plano fora da landing page
    ({"message": "x" * 2001}, "message"),
    ({"extra": {f"c{i}": "v" for i in range(21)}}, "extra"),
    ({"extra": {"aninhado": {"a": 1}}}, "extra"),
    ({"kind": "outro"}, "kind"),
])
def test_dado_ruim_e_recusado_com_o_campo(key, change, field):
    r = _post(key, {**LEAD, **change})
    assert r.status_code == 400 and field in str(r.json())
    assert not PublicLead.objects.exists()


def test_robo_e_envio_repetido_nao_viram_lixo(key):
    assert _post(key, {**LEAD, "website": "http://spam"}).status_code == 201  # finge que deu certo
    assert not PublicLead.objects.exists()
    assert _post(key, LEAD).status_code == 201
    assert _post(key, {**LEAD, "email": "MARIA@loja.com.br"}).status_code == 201  # duplo clique
    assert PublicLead.objects.count() == 1
    assert _post(key, {**LEAD, "form": "contato"}).status_code == 201  # outro formulário conta
    assert PublicLead.objects.count() == 2


def test_limite_de_envios_por_ip(key, monkeypatch):
    from starrp.views.public_site import PublicFormsThrottle

    monkeypatch.setattr(PublicFormsThrottle, "get_rate", lambda self: "2/hour")
    codes = [_post(key, {**LEAD, "email": f"p{i}@x.com"}).status_code for i in range(3)]
    assert codes == [201, 201, 429]
    assert PublicLead.objects.count() == 2


def test_pre_voo_libera_post_so_para_dominio_cadastrado(key):
    client = APIClient()
    ok = client.options(URL, HTTP_ORIGIN=SITE, HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
    assert ok["Access-Control-Allow-Origin"] == SITE and "POST" in ok["Access-Control-Allow-Methods"]
    bad = client.options(URL, HTTP_ORIGIN="https://golpe.com", HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
    assert "Access-Control-Allow-Origin" not in bad


@pytest.mark.parametrize("throttle_path", ["starrp.views.public_site.PublicFormsThrottle",
                                           "starrp.views.hr.CareersSubmitThrottle"])
def test_limite_pelo_escopo_da_classe_vale_sem_throttle_scope_na_view(db, monkeypatch, throttle_path):
    """O ScopedRateThrottle do DRF só lê o escopo da view; sem `throttle_scope` lá, não limitava nada (o envio do
    "Trabalhe conosco" ficava sem limite). O escopo da subclasse agora vale."""
    import importlib

    from rest_framework.test import APIRequestFactory

    module, name = throttle_path.rsplit(".", 1)
    throttle_class = getattr(importlib.import_module(module), name)
    monkeypatch.setattr(throttle_class, "get_rate", lambda self: "1/hour")

    class View:  # sem throttle_scope
        pass

    request = APIRequestFactory().post("/x/", REMOTE_ADDR="10.0.0.9")
    request.user = None
    assert throttle_class().allow_request(request, View()) is True
    assert throttle_class().allow_request(request, View()) is False
