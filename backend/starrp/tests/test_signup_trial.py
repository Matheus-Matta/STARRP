"""Cadastro pelo site (7 dias grátis), bloqueio quando o teste acaba, conta master (mensalidade do assinante na
filial padrão) e a gestão dos assinantes pela tela da conta master."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from starrp.models import Account, AuditLog, FinancialTitle, MasterAction, Plan, RecurringTitle, Subscription
from starrp.models.platform import TRIAL_PLAN
from starrp.services.provisioning import create_account

REGISTER = "/api/v1/auth/register/"
ACCOUNTS = "/api/v1/platform/accounts/"
SIGNUP = {"company": "Oficina do Zé", "document": "12.345.678/0001-95", "phone": "11999990000", "name": "José da Silva",
          "email": "ze@example.com", "username": "ze.oficina", "password": "Uma-senha-forte-123"}


def _login(username, password):
    client = APIClient()
    token = client.post("/api/v1/auth/login/", {"username": username, "password": password}, format="json")
    assert token.status_code == 200, token.content
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.json()['access']}")
    return client


def _expire(account):
    past = timezone.now() - timedelta(minutes=1)
    Account.objects.filter(pk=account.pk).update(trial_ends_at=past)
    Subscription.objects.filter(account=account, status="trial").update(trial_ends_at=past)


def _paid(code="pro", price="149.90"):
    return Plan.objects.create(code=code, name=code.title(), monthly_price=Decimal(price), modules=[])


# ── Cadastro e teste grátis ───────────────────────────────────────────────────

def test_cadastro_cria_conta_usuario_e_plano_de_7_dias_com_tudo_liberado(db):
    response = APIClient().post(REGISTER, SIGNUP, format="json")

    assert response.status_code == 201, response.content
    account = Account.objects.get(name="Oficina do Zé")
    sub = account.subscription
    assert sub.plan.code == TRIAL_PLAN and sub.status == "trial"
    assert timedelta(days=6, hours=23) < sub.trial_ends_at - timezone.now() <= timedelta(days=7)
    assert account.document == "12345678000195" and account.email == "ze@example.com"
    me = _login("ze.oficina", SIGNUP["password"]).get("/api/v1/me/").json()
    assert me["is_account_admin"] and me["name"] == "José da Silva"
    assert {"stock", "finance", "cosmos", "service_orders"} <= set(me["account"]["modules"])
    assert me["account"]["trial_ends_at"] and me["account"]["is_master"] is False


def test_teste_acabou_bloqueia_o_acesso_mas_o_login_explica(db):
    APIClient().post(REGISTER, SIGNUP, format="json")
    account = Account.objects.get(name="Oficina do Zé")
    _expire(account)

    r = _login("ze.oficina", SIGNUP["password"]).get("/api/v1/me/")

    assert r.status_code == 403 and r.json()["error"]["code"] == "trial_expired"
    assert "teste grátis" in r.json()["error"]["message"]


def test_conta_sem_plano_tem_7_dias_com_tudo_e_depois_bloqueia(db):
    account, _store, _user = create_account(name="Sem Plano", admin_username="semplano", admin_password="senha123")
    assert account.trial_ends_at is not None
    assert "finance" in account.active_modules()
    assert _login("semplano", "senha123").get("/api/v1/me/").status_code == 200

    _expire(account)
    account.refresh_from_db()

    assert account.trial_expired() and _login("semplano", "senha123").get("/api/v1/me/").status_code == 403


def test_assinar_um_plano_libera_a_conta_bloqueada(db):
    APIClient().post(REGISTER, SIGNUP, format="json")
    account = Account.objects.get(name="Oficina do Zé")
    _expire(account)
    sub = account.subscription
    sub.plan, sub.status = _paid(), "active"
    sub.save()

    assert _login("ze.oficina", SIGNUP["password"]).get("/api/v1/me/").status_code == 200


@pytest.mark.parametrize("change, field", [
    ({"username": "ze oficina"}, "username"), ({"password": "123"}, "password"), ({"document": "123"}, "document"),
    ({"website": "http://spam"}, None)])
def test_cadastro_recusa_dado_ruim_e_robo(db, change, field):
    r = APIClient().post(REGISTER, {**SIGNUP, **change}, format="json")
    assert r.status_code == 400 and not Account.objects.filter(name="Oficina do Zé").exists()
    if field:
        assert field in str(r.json())


def test_cadastro_recusa_usuario_que_ja_existe_e_pode_ser_fechado(db, ctx, settings):
    taken = APIClient().post(REGISTER, {**SIGNUP, "username": ctx.admin.username.upper()}, format="json")
    settings.PUBLIC_SIGNUP_ENABLED = False
    closed = APIClient().post(REGISTER, SIGNUP, format="json")

    assert taken.status_code == 400 and "já existe" in str(taken.json())
    assert closed.status_code == 403 and closed.json()["error"]["code"] == "signup_closed"


def test_conta_nova_entra_pelo_usuario_ou_pelo_email(db):
    assert APIClient().post(REGISTER, SIGNUP, format="json").status_code == 201
    by_user = _login("ze.oficina", SIGNUP["password"]).get("/api/v1/me/").json()
    by_email = _login("ZE@Example.com", SIGNUP["password"]).get("/api/v1/me/").json()
    assert by_user["username"] == by_email["username"] == "ze.oficina"
    wrong = APIClient().post("/api/v1/auth/login/", {"username": "ze@example.com", "password": "errada-123"},
                             format="json")
    assert wrong.status_code == 401


def test_cadastro_sem_usuario_gera_pelo_email_e_entra_pelo_email(db, ctx):
    """O site não pede mais usuário: nasce da parte antes do @, com número se já existir, e o login é pelo e-mail."""
    ctx.admin.username = "maria"
    ctx.admin.save(update_fields=["username"])
    no_user = {k: v for k, v in SIGNUP.items() if k != "username"}
    r = APIClient().post(REGISTER, {**no_user, "email": "Maria@Example.com"}, format="json")

    assert r.status_code == 201, r.content
    assert r.json()["username"] == "maria2"
    me = _login("maria@example.com", SIGNUP["password"]).get("/api/v1/me/").json()
    assert me["username"] == "maria2"


def test_cadastro_recusa_email_que_ja_tem_login(db, ctx):
    ctx.admin.email = "dono@example.com"
    ctx.admin.save(update_fields=["email"])
    r = APIClient().post(REGISTER, {**SIGNUP, "email": "DONO@example.com"}, format="json")
    assert r.status_code == 400 and "já tem cadastro" in str(r.json())
    assert not Account.objects.filter(name="Oficina do Zé").exists()


def test_email_de_mais_de_um_usuario_nao_entra_pelo_email(db, ctx):
    """Usuários antigos podem dividir o e-mail: ambíguo não escolhe um deles — entra só pelo usuário."""
    other = ctx.user("outro", "seller")
    for user in (ctx.admin, other):
        user.email = "loja@example.com"
        user.set_password("Senha-comum-123")
        user.save()
    r = APIClient().post("/api/v1/auth/login/", {"username": "loja@example.com", "password": "Senha-comum-123"},
                         format="json")
    assert r.status_code == 401
    assert _login("outro", "Senha-comum-123")


# ── Conta master ──────────────────────────────────────────────────────────────

def _master(ctx, actions=(MasterAction.SUBSCRIPTION_RECEIVABLE,)):
    Account.objects.filter(pk=ctx.account.pk).update(is_master=True, master_store=ctx.store, master_actions=list(actions))
    ctx.account.refresh_from_db()
    return ctx.account


def test_assinatura_paga_vira_mensalidade_na_filial_da_conta_master(ctx, other):
    master = _master(ctx)
    Account.objects.filter(pk=other.account.pk).update(document="12345678000195", email="outra@example.com")
    other.account.refresh_from_db()
    pro = _paid()

    sub = Subscription.objects.create(account=other.account, plan=pro, status="active", current_period_start=timezone.now())
    rec = RecurringTitle.all_objects.get(account=master)

    assert rec.store == ctx.store and rec.amount == Decimal("149.90") and rec.frequency == "monthly" and rec.is_active
    assert rec.customer.name == "Outra Loja" and rec.customer.document == "12345678000195"
    assert FinancialTitle.all_objects.filter(recurring=rec).exists()  # a primeira já nasce
    sub.refresh_from_db()
    assert sub.metadata["master_recurring"] == str(rec.pk)

    sub.plan = _paid("max", "299.00")
    sub.save()
    rec.refresh_from_db()
    assert rec.amount == Decimal("299.00") and RecurringTitle.all_objects.filter(account=master).count() == 1

    sub.status = "canceled"
    sub.save()
    rec.refresh_from_db()
    assert not rec.is_active and rec.end_date == timezone.localdate()


def test_sem_a_acao_ou_em_teste_ou_plano_gratis_nao_lanca_nada(ctx, other):
    _master(ctx, actions=())
    Subscription.objects.create(account=other.account, plan=_paid(), status="active")
    _master(ctx)
    third, _s, _u = create_account(name="Terceira", admin_username="terc", admin_password="senha123")
    Subscription.objects.create(account=third, plan=_paid("pro2"), status="trial",
                                trial_ends_at=timezone.now() + timedelta(days=7))

    assert not RecurringTitle.all_objects.filter(account=ctx.account).exists()


def test_conta_master_nunca_e_bloqueada(ctx):
    _master(ctx)
    Account.objects.filter(pk=ctx.account.pk).update(trial_ends_at=timezone.now() - timedelta(days=30))

    assert ctx.client().get("/api/v1/me/").json()["account"]["is_master"] is True


def test_so_uma_conta_master(ctx, other):
    from django.db import IntegrityError

    _master(ctx)
    with pytest.raises(IntegrityError):
        Account.objects.filter(pk=other.account.pk).update(is_master=True)


# ── Gestão dos assinantes pela conta master ───────────────────────────────────

def test_gestao_so_existe_para_o_admin_da_conta_master(ctx, other):
    _master(ctx)
    seller = ctx.user("vendedor", "seller")

    assert other.client().get(ACCOUNTS).status_code == 404
    assert ctx.client(seller).get(ACCOUNTS).status_code == 404
    assert other.client().post(f"{ACCOUNTS}{ctx.account.pk}/status/", {"status": "suspended"}, format="json").status_code == 404
    rows = ctx.client().get(ACCOUNTS).json()
    names = {r["name"] for r in rows["results"]}
    assert {"Loja Teste", "Outra Loja"} <= names
    assert "cosmos_api_key" not in str(rows) and "password" not in str(rows)


def test_master_estende_o_teste_troca_o_plano_e_suspende(ctx, other):
    _master(ctx)
    _expire(other.account)
    Account.objects.filter(pk=other.account.pk).update(trial_ends_at=timezone.now() - timedelta(minutes=1))
    api = ctx.client()
    assert api.get(ACCOUNTS, {"state": "blocked"}).json()["results"][0]["name"] == "Outra Loja"

    extended = api.post(f"{ACCOUNTS}{other.account.pk}/trial/", {"days": 5}, format="json")
    assert extended.status_code == 200 and extended.json()["state"] == "trial"
    assert other.client().get("/api/v1/me/").status_code == 200

    pro = _paid()
    plan = api.post(f"{ACCOUNTS}{other.account.pk}/plan/", {"plan": str(pro.pk), "status": "active"}, format="json")
    assert plan.status_code == 200 and plan.json()["plan"]["name"] == "Pro" and plan.json()["state"] == "active"
    assert RecurringTitle.all_objects.filter(account=ctx.account, amount=Decimal("149.90")).exists()

    suspended = api.post(f"{ACCOUNTS}{other.account.pk}/status/", {"status": "suspended"}, format="json")
    assert suspended.json()["state"] == "suspended" and other.client().get("/api/v1/me/").status_code == 403
    own = api.post(f"{ACCOUNTS}{ctx.account.pk}/status/", {"status": "suspended"}, format="json")
    assert own.status_code == 422
    assert AuditLog.all_objects.filter(account=ctx.account, entity="account", object_id=str(other.account.pk)).count() == 3
