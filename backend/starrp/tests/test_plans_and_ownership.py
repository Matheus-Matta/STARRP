"""Planos (limites, troca de plano, rota pública da landing page), chave própria da OpenAI por conta e a permissão
"só os vinculados a ele" (`<área>.own_only`)."""
from decimal import Decimal
from unittest import mock

import pytest
from rest_framework.test import APIClient

from starrp.models import Customer, Module, Permission, Plan, PublicApiKey, RecordFollower, Subscription, UserProfile
from starrp.services.cosmos import agent

C = "/api/v1/customers/"
PUB = "/api/v1/public/plans/"


def _plan(code="basico", **fields):
    defaults = {"name": code.title(), "monthly_price": Decimal("99.90"), "max_stores": 0, "max_users": 0,
                "modules": []}
    return Plan.objects.create(code=code, **{**defaults, **fields})


# ── Limites e troca de plano ──────────────────────────────────────────────────

def test_limite_do_plano_barra_o_cadastro_e_sem_plano_nao_tem_limite(ctx):
    api = ctx.client()
    assert api.post(C, {"name": "Um"}, format="json").status_code == 201
    Subscription.objects.create(account=ctx.account, plan=_plan(max_customers=2))
    assert api.post(C, {"name": "Dois"}, format="json").status_code == 201
    r = api.post(C, {"name": "Três"}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "plan_limit"
    assert "até 2 clientes" in r.json()["error"]["message"]


def test_usuario_reativado_conta_no_limite(ctx):
    Subscription.objects.create(account=ctx.account, plan=_plan(max_users=1))  # o admin já ocupa a vaga
    with pytest.raises(Exception, match="usuários ativos"):
        ctx.user("novo", "seller")


def test_pdv_nao_tem_limite_proprio_um_terminal_por_usuario(ctx):
    from starrp.models import Terminal

    Subscription.objects.create(account=ctx.account, plan=_plan(max_users=2))
    for n in range(2):
        Terminal.all_objects.create(account=ctx.account, store=ctx.store, installation_id=f"pdv-{n}")
    with pytest.raises(Exception, match="até 2 terminais"):
        Terminal.all_objects.create(account=ctx.account, store=ctx.store, installation_id="pdv-3")


def test_trocar_o_plano_aplica_modulos_e_limites_de_consumo(ctx):
    basic = _plan("basico", modules=[], cosmos_monthly_tokens=100_000, price_monthly_requests=50)
    pro = _plan("pro", modules=["finance", "proposals"], cosmos_monthly_tokens=2_000_000, seo_monthly_requests=900)
    sub = Subscription.objects.create(account=ctx.account, plan=basic)
    ctx.account.refresh_from_db()
    assert ctx.account.cosmos_monthly_tokens == 100_000 and ctx.account.price_monthly_requests == 50
    assert not ctx.account.has_module("finance")

    sub.plan = pro
    sub.save()
    ctx.account.refresh_from_db()
    assert ctx.account.cosmos_monthly_tokens == 2_000_000 and ctx.account.seo_monthly_requests == 900
    assert ctx.account.has_module("finance") and ctx.account.has_module("proposals")
    # Salvar a assinatura sem trocar o plano não desfaz ajuste que o suporte fez na conta.
    ctx.account.cosmos_monthly_tokens = 5
    ctx.account.save()
    sub.status = Subscription.Status.ACTIVE
    sub.save()
    ctx.account.refresh_from_db()
    assert ctx.account.cosmos_monthly_tokens == 5


# ── Rota pública (landing page) ───────────────────────────────────────────────

@pytest.fixture
def site(db):
    _plan("basico", features="PDV\nNFC-e", is_featured=True, modules=["finance"], max_users=3)
    _plan("interno", is_public=False)
    return PublicApiKey.objects.create(name="Landing", allowed_origins="https://www.starrp.com.br\nhttps://starrp.com.br/")


def test_planos_publicos_com_chave_e_dominio_permitido(site):
    client = APIClient()
    r = client.get(PUB, HTTP_X_PUBLIC_KEY=site.token, HTTP_ORIGIN="https://starrp.com.br")
    assert r.status_code == 200, r.json()
    assert r["Access-Control-Allow-Origin"] == "https://starrp.com.br"
    plans = r.json()["plans"]
    assert [p["code"] for p in plans] == ["basico"]  # o interno não sai
    assert plans[0]["features"] == ["PDV", "NFC-e"] and plans[0]["limits"]["users"] == 3
    assert plans[0]["limits"]["terminals"] == 3  # um PDV por usuário
    assert plans[0]["modules"] == [{"code": "finance", "name": "Financeiro"}]
    # O servidor do site manda o Origin dele; o Referer do domínio também vale. Sem dizer de onde vem: recusado.
    assert client.get(f"{PUB}?key={site.token}", HTTP_ORIGIN="https://www.starrp.com.br").status_code == 200
    assert client.get(PUB, HTTP_X_PUBLIC_KEY=site.token, HTTP_REFERER="https://starrp.com.br/planos").status_code == 200
    assert client.get(f"{PUB}?key={site.token}").status_code == 403
    assert client.get(PUB, HTTP_X_PUBLIC_KEY=site.token, HTTP_REFERER="https://golpe.com/starrp.com.br").status_code == 403


def test_planos_publicos_recusam_outro_dominio_e_chave_errada(site):
    client = APIClient()
    other = client.get(PUB, HTTP_X_PUBLIC_KEY=site.token, HTTP_ORIGIN="https://golpe.com")
    assert other.status_code == 403 and "Access-Control-Allow-Origin" not in other
    assert client.get(PUB, HTTP_X_PUBLIC_KEY="pk_errada").status_code == 403
    assert client.get(PUB).status_code == 403
    site.is_active = False
    site.save()
    assert client.get(PUB, HTTP_X_PUBLIC_KEY=site.token, HTTP_ORIGIN="https://starrp.com.br").status_code == 403


def test_pre_voo_so_libera_dominio_cadastrado(site):
    client = APIClient()
    ok = client.options(PUB, HTTP_ORIGIN="https://www.starrp.com.br", HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET")
    assert ok["Access-Control-Allow-Origin"] == "https://www.starrp.com.br"
    assert "X-Public-Key" in ok["Access-Control-Allow-Headers"]
    bad = client.options(PUB, HTTP_ORIGIN="https://golpe.com", HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET")
    assert "Access-Control-Allow-Origin" not in bad


# ── Chave própria da OpenAI ───────────────────────────────────────────────────

def test_chave_propria_da_openai_vale_so_para_a_conta(ctx, other, settings):
    settings.OPENAI_API_KEY = ""
    assert not agent.enabled(ctx.account)
    ctx.account.cosmos_api_key = "sk-da-conta"
    ctx.account.save()
    ctx.account.refresh_from_db()
    assert agent.api_key(ctx.account) == "sk-da-conta" and agent.enabled(ctx.account)
    assert not agent.enabled(other.account)
    settings.OPENAI_API_KEY = "sk-plataforma"
    assert agent.api_key(other.account) == "sk-plataforma" and agent.api_key(ctx.account) == "sk-da-conta"
    assert not hasattr(ctx.account.history.first(), "cosmos_api_key")  # segredo fora do histórico


# ── Só os vinculados a ele ────────────────────────────────────────────────────

def _restrict(ctx, user, code="partners.own_only"):
    profile = UserProfile.all_objects.get(user=user)
    profile.extra_permissions.add(Permission.objects.get(code=code))


def test_so_os_vinculados_ve_e_edita_so_os_dele(ctx):
    seller = ctx.user("vendedor", "seller")
    _restrict(ctx, seller)
    admin, mine = ctx.client(), ctx.client(seller)
    others = admin.post(C, {"name": "Do admin"}, format="json").json()
    followed = admin.post(C, {"name": "Acompanhado"}, format="json").json()
    own = mine.post(C, {"name": "Meu cliente"}, format="json").json()
    RecordFollower.all_objects.create(account=ctx.account, entity="customer", object_id=followed["id"], user=seller,
                                      role=RecordFollower.Role.FOLLOWER)

    names = {row["name"] for row in mine.get(C).json()["results"]}
    assert names == {"Meu cliente", "Acompanhado"}
    assert mine.get(f"{C}{others['id']}/").status_code == 404
    assert mine.patch(f"{C}{others['id']}/", {"name": "Peguei"}, format="json").status_code == 404
    assert mine.delete(f"{C}{others['id']}/").status_code == 404
    assert mine.patch(f"{C}{own['id']}/", {"name": "Meu cliente 2"}, format="json").status_code == 200
    # Quem não tem a restrição (e o admin) vê tudo.
    assert admin.get(C).json()["count"] == 3
    assert Customer.all_objects.get(pk=others["id"]).name == "Do admin"


def test_restricao_nao_entra_no_pacote_da_direcao_e_vale_por_area(ctx):
    director = ctx.user("diretora", "director")
    assert not any(code.endswith(".own_only") for code in UserProfile.all_objects.get(user=director).permission_codes())
    seller = ctx.user("vend2", "seller")
    _restrict(ctx, seller, "sales.own_only")  # restrição só de vendas: clientes continuam todos
    ctx.client().post(C, {"name": "Do admin"}, format="json")
    assert ctx.client(seller).get(C).json()["count"] == 1


def test_por_restricao_qualquer_um_pode_mas_tirar_a_propria_nao(ctx):
    manager = ctx.user("gerente", "manager")
    seller = ctx.user("vend3", "seller")
    profile = UserProfile.all_objects.get(user=seller)
    code = Permission.objects.get(code="partners.own_only")
    url = f"/api/v1/users/{profile.pk}/"
    r = ctx.client(manager).patch(url, {"extra_permissions": [str(code.pk)]}, format="json")
    assert r.status_code == 200, r.json()
    # Gerente também restrito não tira a restrição de outro (o outro passaria a ver mais que ele).
    _restrict(ctx, manager)
    lifted = ctx.client(manager).patch(url, {"extra_permissions": []}, format="json")
    assert lifted.status_code == 400


def test_plano_master_libera_tudo_e_nao_sai_na_landing(ctx, site):
    from starrp.services import plans

    master = plans.ensure_master()  # no banco de verdade, nasce na migração 0011
    Subscription.objects.create(account=ctx.account, plan=master)
    ctx.account.refresh_from_db()
    from starrp.models import Module

    assert ctx.account.active_modules() == {value for value, _label in Module.choices}
    assert ctx.account.cosmos_monthly_tokens == 0  # sem limite
    for n in range(3):
        assert ctx.client().post(C, {"name": f"Cliente {n}"}, format="json").status_code == 201
    body = APIClient().get(PUB, HTTP_X_PUBLIC_KEY=site.token, HTTP_ORIGIN="https://starrp.com.br").json()
    codes = [p["code"] for p in body["plans"]]
    assert "master" not in codes and codes == ["basico"]


def test_chave_publica_digitada_no_superadmin(db):
    key = PublicApiKey.objects.create(name="Site", token="minha-chave-2026", allowed_origins="https://starrp.com.br")
    assert key.token == "minha-chave-2026"
    assert PublicApiKey.objects.create(name="Outro", allowed_origins="https://x.com").token.startswith("pk_")


# ── Os três planos de venda (migração 0024) ─────────────────────────────────────

def _default_plans():
    import importlib

    from django.apps import apps

    # Como em produção: a 0024 cria os planos e a 0027 revê (preço, IA fora, PDV = usuários, sem `max_terminals`).
    created = importlib.import_module("starrp.migrations.0024_default_plans")
    revised = importlib.import_module("starrp.migrations.0027_plans_without_ai_and_pdv_limit")
    plans = {code: {k: v for k, v in data.items() if k != "max_terminals"} for code, data in created.PLANS.items()}
    with mock.patch.object(created, "PLANS", plans):
        created.create_plans(apps, None)
    revised.revise_plans(apps, None)
    importlib.import_module("starrp.migrations.0028_plan_prices_and_simples").revise_plans(apps, None)
    return {code: {**data, "modules": [m for m in data["modules"] if m not in revised.AI_MODULES]}
            for code, data in plans.items()}


def test_migracao_cria_basico_profissional_em_destaque_e_business(db):
    plans = _default_plans()
    modules = {value for value, _label in Module.choices}
    for data in plans.values():
        assert set(data["modules"]) <= modules - {"base"}  # só módulo que existe, nunca "*"
    rows = list(Plan.objects.filter(code__in=[*plans, "simples"]).order_by("sort_order"))
    assert [p.code for p in rows] == ["simples", "basico", "profissional", "business"]
    assert [p.code for p in rows if p.is_featured] == ["profissional"]
    assert all(p.is_public and p.is_active and p.trial_days == 7 for p in rows)
    assert rows[0].monthly_price < rows[1].monthly_price < rows[2].monthly_price < rows[3].monthly_price
    assert len(set(rows[0].modules)) < len(set(rows[1].modules)) < len(set(rows[2].modules)) < len(set(rows[3].modules))
    assert [p.monthly_price for p in rows] == [Decimal("150.00"), Decimal("490.00"), Decimal("1190.00"),
                                               Decimal("2490.00")]
    assert [p.yearly_price for p in rows] == [Decimal("1500.00"), Decimal("4900.00"), Decimal("11900.00"),
                                              Decimal("24900.00")]
    # Nenhum plano de venda é ilimitado em filiais e usuários (PDV = usuários): Business até 5 lojas e 20 usuários.
    assert [(p.max_stores, p.max_users) for p in rows] == [(1, 1), (1, 3), (3, 10), (5, 20)]
    # Simples: só o base (PDV, catálogo, notas) e o estoque.
    assert rows[0].modules == ["stock"]
    # IA (Cosmos, Precificação, SEO) é adicional sob consulta: nenhum plano a inclui nem a anuncia.
    for plan in rows:
        assert not {"cosmos", "pricing", "seo"} & set(plan.modules)
        assert not any(word in plan.features + plan.description for word in ("Cosmos", "IA", "Precificação", "SEO"))


def test_modulo_fora_do_plano_some_e_volta_com_o_plano(ctx):
    """O plano liga e desliga os módulos: Básico não tem RH; subir para o Profissional libera na hora."""
    _default_plans()
    api = ctx.client()
    sub = Subscription.objects.create(account=ctx.account, plan=Plan.objects.get(code="basico"),
                                      status=Subscription.Status.ACTIVE)
    assert api.get("/api/v1/hr/employees/").status_code == 403
    assert api.get("/api/v1/boards/").status_code == 200
    assert "hr" not in api.get("/api/v1/me/").json()["account"]["modules"]
    sub.plan = Plan.objects.get(code="profissional")
    sub.save()
    assert api.get("/api/v1/hr/employees/").status_code == 200
    assert "hr" in api.get("/api/v1/me/").json()["account"]["modules"]
    assert api.get("/api/v1/market-offers/").status_code == 403  # Precificação só no Business
