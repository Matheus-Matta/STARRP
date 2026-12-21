"""Mensagens ao cliente (E-mail SMTP da conta e WhatsApp pelo StarChats) e avisos aos usuários por e-mail (SMTP do
.env): a cobrança gerada vai ao cliente com o PDF, o lembrete e o atraso saem uma vez, as regras valem, e o servidor
só conecta em endereço público."""
import socket
from datetime import date
from unittest import mock

import pytest
from django.core import mail

from starrp.models import Installment, Integration, Notification, OutboundMessage, StoreRule, UserProfile
from starrp.services import customer_messages, notifications
from starrp.services.integrations import handler
from starrp.tests.test_charges_asaas import FakeAsaas, _charge, fin  # noqa: F401 — fixture
from starrp.tests.test_charges_stripe import I, T, _Response, _title

PUBLIC = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
DNS = "starrp.services.integrations.base.socket.getaddrinfo"
STARCHATS = "starrp.services.integrations.starchats.requests.request"
ALL = ["send_charge", "due_reminder", "overdue_notice"]


@pytest.fixture(autouse=True)
def public_dns():
    with mock.patch(DNS, return_value=PUBLIC):
        yield


def email_on(ctx, purposes, **days):
    """Os e-mails ao cliente se ligam na regra da filial (todas as regras da conta)."""
    StoreRule.all_objects.filter(account=ctx.account).update(**{f"email_{p}": True for p in purposes}, **days)


def _smtp(ctx, rules=None, purposes=ALL):
    email_on(ctx, purposes)
    return Integration.all_objects.create(
        account=ctx.account, kind="email_smtp", name="E-mail", is_active=True,
        fields={"host": "smtp.example.com", "port": "587", "security": "starttls", "username": "fin@loja.com",
                "password": "segredo", "from_email": "fin@loja.com", "from_name": "Financeiro", "remind_days": "3",
                "overdue_days": "1"},
        purposes=purposes, rules=rules if rules is not None else {p: {} for p in purposes})


class FakeStarChats:
    def __init__(self, existing=False):
        self.calls, self.existing = [], existing

    def __call__(self, method, url, headers=None, timeout=None, allow_redirects=True, json=None, params=None):
        self.calls.append((method, url.split("/accounts/12", 1)[1], json, params, headers))
        path = url.split("/accounts/12", 1)[1]
        if path == "/inboxes":
            return _Response(200, {"payload": [{"id": 3, "name": "WhatsApp Loja", "channel_type": "Channel::Whatsapp"},
                                               {"id": 4, "name": "Site", "channel_type": "Channel::WebWidget"}]})
        if path == "/contacts" and method == "POST":
            if self.existing:
                return _Response(422, {"message": "Phone number has already been taken"})
            return _Response(200, {"payload": {"contact": {"id": 7}, "contact_inbox": {"source_id": "src-7"}}})
        if path == "/contacts/search":
            return _Response(200, {"payload": [{"id": 8, "phone_number": "+5541999990000",
                                                "contact_inboxes": [{"inbox": {"id": 3}, "source_id": "src-8"}]}]})
        if path == "/conversations":
            return _Response(200, {"id": 99})
        if path.endswith("/messages"):
            return _Response(200, {"id": 555})
        return _Response(404, {})


def _starchats(ctx):
    return Integration.all_objects.create(
        account=ctx.account, kind="starchats", name="StarChats", is_active=True,
        fields={"base_url": "https://chat.loja.com", "account_id": "12", "api_token": "tok", "inbox_id": "",
                "language": "pt_BR", "charge_template": "cobranca", "charge_params": "cliente,valor,link",
                "overdue_template": "atraso", "overdue_params": "cliente,vencimento"},
        purposes=ALL, rules={p: {} for p in ALL})


def test_cobranca_gerada_vai_por_email_com_pdf_uma_vez(fin, django_capture_on_commit_callbacks):  # noqa: F811
    _smtp(fin)
    api = fin.client()
    parts = _title(api, fin.customer)
    with django_capture_on_commit_callbacks(execute=True):
        assert _charge(api, parts[0], FakeAsaas()).status_code == 200

    assert len(mail.outbox) == 1
    sent = mail.outbox[0]
    assert sent.to == ["bia@example.com"] and sent.from_email == '"Financeiro" <fin@loja.com>'
    assert "R$ 100,00" in sent.body and "10/01/2027" in sent.body and "https://sandbox.asaas.com/i/pay_1" in sent.body
    assert [(name, mime) for name, _content, mime in sent.attachments] == [("boleto-parcela-1-pay_1.pdf", "application/pdf")]
    row = OutboundMessage.all_objects.get()
    assert (row.status, row.purpose, row.channel) == ("sent", "send_charge", "email")

    charge = row.charge
    assert customer_messages.charge_created(charge.pk) == 0  # de novo: a chave segura
    assert len(mail.outbox) == 1
    events = api.get(f"{T}{charge.installment.title_id}/activity/").json()["events"]
    message = next(e for e in events if e["kind"] == "message")
    assert message["label"].startswith("Cobrança enviada por e-mail") and message["tone"] == "success"


def test_email_desligado_na_regra_da_filial_nao_vai(fin, django_capture_on_commit_callbacks):  # noqa: F811
    _smtp(fin, purposes=["due_reminder"])  # a ação ligada na integração não conta: quem decide é a regra da filial
    Integration.all_objects.filter(kind="email_smtp").update(purposes=ALL, rules={p: {} for p in ALL})
    api = fin.client()
    parts = _title(api, fin.customer)
    with django_capture_on_commit_callbacks(execute=True):
        _charge(api, parts[0], FakeAsaas())
    assert mail.outbox == [] and not OutboundMessage.all_objects.exists()


def test_sem_smtp_da_conta_sai_pelo_email_do_sistema(fin, django_capture_on_commit_callbacks, settings):  # noqa: F811
    settings.DEFAULT_FROM_EMAIL = "Starrp <avisos@starrp.com.br>"
    fin.account.email = "contato@loja.com"
    fin.account.save(update_fields=["email"])
    email_on(fin, ["send_charge"])
    api = fin.client()
    parts = _title(api, fin.customer)
    with django_capture_on_commit_callbacks(execute=True):
        assert _charge(api, parts[0], FakeAsaas()).status_code == 200
    sent = mail.outbox[0]
    assert len(mail.outbox) == 1 and sent.to == ["bia@example.com"]
    assert sent.from_email == f'"{fin.account.name}" <avisos@starrp.com.br>' and sent.reply_to == ["contato@loja.com"]
    assert [name for name, _content, _mime in sent.attachments] == ["boleto-parcela-1-pay_1.pdf"]
    row = OutboundMessage.all_objects.get()
    assert (row.status, row.integration_id, row.channel) == ("sent", None, "email")
    assert customer_messages.charge_created(row.charge_id) == 0 and len(mail.outbox) == 1  # a chave segura também aqui
    events = api.get(f"{T}{row.installment.title_id}/activity/").json()["events"]
    assert "(E-mail do sistema)" in next(e for e in events if e["kind"] == "message")["label"]


def test_smtp_da_conta_tira_o_email_do_sistema(fin):  # noqa: F811
    assert [o["id"] for o in fin.client().get(f"{I}message-options/").json()] == ["system"]
    _smtp(fin)
    assert [o["kind"] for o in fin.client().get(f"{I}message-options/").json()] == ["email_smtp"]
    Integration.all_objects.filter(kind="email_smtp").update(is_active=False)
    assert [o["id"] for o in fin.client().get(f"{I}message-options/").json()] == ["system"]


def test_cada_filial_liga_os_seus_emails_e_os_dias(fin):  # noqa: F811
    from starrp.models import Store

    _title(fin.client(), fin.customer)  # parcelas em 10/01 e 10/02/2027, na filial padrão
    StoreRule.all_objects.filter(pk=fin.store.rule_id).update(email_due_reminder=True, email_remind_days=5)
    other = StoreRule.all_objects.create(account=fin.account, name="Quiosque", email_due_reminder=False)
    assert customer_messages.daily(date(2027, 1, 7)) == 0  # 3 dias antes: a regra diz 5
    assert customer_messages.daily(date(2027, 1, 5)) == 1 and mail.outbox[0].to == ["bia@example.com"]
    Store.all_objects.filter(pk=fin.store.pk).update(rule=other)  # a filial passou para a regra sem lembrete
    assert customer_messages.daily(date(2027, 2, 5)) == 0


def test_lembrete_e_atraso_saem_uma_vez_no_dia_certo(fin):  # noqa: F811
    _smtp(fin)
    _title(fin.client(), fin.customer)  # parcelas em 10/01 e 10/02/2027

    assert customer_messages.daily(date(2027, 1, 6)) == 0  # 4 dias antes: ainda não
    assert customer_messages.daily(date(2027, 1, 7)) == 1  # 3 dias antes
    assert customer_messages.daily(date(2027, 1, 7)) == 0  # rodou de novo: não repete
    assert mail.outbox[0].subject == "Lembrete: Mensalidade vence em 10/01/2027"
    assert customer_messages.daily(date(2027, 1, 11)) == 1  # 1 dia depois, sem pagamento
    assert mail.outbox[1].subject == "Parcela em aberto: Mensalidade"

    first = Installment.all_objects.get(title__customer=fin.customer, number=2)
    first.status = "paid"
    first.save(update_fields=["status"])
    assert customer_messages.daily(date(2027, 2, 7)) == 0  # paga: sem lembrete


def test_cliente_sem_email_fica_registrado_como_nao_enviado(fin):  # noqa: F811
    _smtp(fin)
    fin.customer.email = ""
    fin.customer.save(update_fields=["email"])
    _title(fin.client(), fin.customer)
    customer_messages.daily(date(2027, 1, 7))
    row = OutboundMessage.all_objects.get()
    assert (row.status, row.error) == ("skipped", "cliente sem e-mail") and mail.outbox == []


def test_starchats_manda_o_modelo_e_reusa_a_conversa(fin):  # noqa: F811
    _starchats(fin)
    fin.customer.phone = "(41) 99999-0000"
    fin.customer.save(update_fields=["phone"])
    api = fin.client()
    parts = _title(api, fin.customer)
    fake = FakeStarChats()
    with mock.patch(STARCHATS, fake):
        first = api.post(f"{I}{parts[0]['id']}/notify/", {}, format="json")
        again = api.post(f"{I}{parts[0]['id']}/notify/", {}, format="json")

    assert first.status_code == 200, first.json()
    assert first.json()[0] | {} == {"integration": first.json()[0]["integration"], "channel": "whatsapp",
                                    "status": "sent", "to": "5541999990000", "error": ""}
    assert again.json()[0]["status"] == "sent"
    posts = [c for c in fake.calls if c[0] == "POST"]
    assert [c[1] for c in posts] == ["/contacts", "/conversations", "/conversations/99/messages",
                                     "/conversations/99/messages"]
    contact = posts[0][2]
    assert contact["phone_number"] == "+5541999990000" and contact["inbox_id"] == 3  # a única caixa de WhatsApp
    template = posts[2][2]["template_params"]
    assert template["name"] == "cobranca" and template["language"] == "pt_BR"
    assert template["processed_params"] == {"body": {"1": "Bia", "2": "R$ 100,00", "3": "-"}}
    assert all(c[4]["api_access_token"] == "tok" for c in fake.calls)


def test_starchats_acha_contato_que_ja_existe_pelo_telefone(fin):  # noqa: F811
    _starchats(fin)
    fin.customer.phone = "41999990000"
    fin.customer.save(update_fields=["phone"])
    parts = _title(fin.client(), fin.customer)
    fake = FakeStarChats(existing=True)
    with mock.patch(STARCHATS, fake):
        r = fin.client().post(f"{I}{parts[0]['id']}/notify/", {}, format="json")
    assert r.json()[0]["status"] == "sent", r.json()
    assert next(c for c in fake.calls if c[1] == "/conversations")[2]["source_id"] == "src-8"


def test_starchats_sem_modelo_registra_a_falha(fin):  # noqa: F811
    row = _starchats(fin)
    row.fields = {**row.fields, "charge_template": ""}
    row.save(update_fields=["fields"])
    fin.customer.phone = "41999990000"
    fin.customer.save(update_fields=["phone"])
    parts = _title(fin.client(), fin.customer)
    with mock.patch(STARCHATS, FakeStarChats()):
        r = fin.client().post(f"{I}{parts[0]['id']}/notify/", {}, format="json")
    assert r.json()[0]["status"] == "failed" and "modelo" in r.json()[0]["error"]


def test_enviar_ao_cliente_sem_integracao_vai_pelo_email_do_sistema(fin):  # noqa: F811
    api = fin.client()
    parts = _title(api, fin.customer)
    r = api.post(f"{I}{parts[0]['id']}/notify/", {}, format="json")  # o botão não depende da regra da filial
    assert r.status_code == 200 and r.json()[0]["status"] == "sent" and len(mail.outbox) == 1
    assert api.post(f"{I}{parts[0]['id']}/notify/", {"integration": "outra"}, format="json").status_code == 422


# ── Segurança: o servidor só conecta em endereço público ─────────────────────

@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "172.17.0.2", "192.168.1.10", "169.254.169.254", "::1"])
def test_smtp_e_starchats_recusam_endereco_interno(fin, address):  # noqa: F811
    private = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))]
    with mock.patch(DNS, return_value=private), mock.patch(STARCHATS) as http:
        smtp = handler(_smtp(fin)).test()
        chat = handler(_starchats(fin)).test()
    assert not smtp.ok and "endereço interno" in smtp.message
    assert not chat.ok and "endereço interno" in chat.message
    http.assert_not_called()


def test_cadastro_recusa_porta_fora_do_smtp_e_starchats_sem_https(ctx):
    api = ctx.client()
    base = {"kind": "email_smtp", "name": "E-mail", "is_active": True, "purposes": []}
    fields = {"host": "redis", "security": "starttls", "username": "u", "password": "p", "from_email": "a@b.com"}
    r = api.post("/api/v1/integrations/", {**base, "fields": {**fields, "port": "6379"}}, format="json")
    assert r.status_code == 400 and "port" in str(r.json())
    r = api.post("/api/v1/integrations/", {"kind": "starchats", "name": "S", "is_active": True, "purposes": [],
                                           "fields": {"base_url": "http://chat.loja.com", "account_id": "1",
                                                      "api_token": "t"}}, format="json")
    assert r.status_code == 400 and "base_url" in str(r.json())


def test_senha_do_smtp_e_token_do_starchats_nao_voltam_para_a_tela(fin):  # noqa: F811
    _smtp(fin)
    _starchats(fin)
    rows = {row["kind"]: row for row in fin.client().get("/api/v1/integrations/").json()["results"]}
    assert rows["email_smtp"]["fields"]["password"] == "••••••••"
    assert rows["starchats"]["fields"]["api_token"] == "••••••••"


# ── Avisos aos usuários por e-mail (SMTP da plataforma) ──────────────────────

@pytest.mark.parametrize(("choice", "level", "sent"), [
    ("important", "warning", 1), ("important", "info", 0), ("all", "info", 1), ("off", "error", 0)])
def test_aviso_ao_usuario_vai_por_email_conforme_a_escolha(ctx, django_capture_on_commit_callbacks, choice, level, sent):
    user = ctx.user("gerente", "manager")
    user.email = "gerente@loja.com"
    user.save(update_fields=["email"])
    UserProfile.all_objects.filter(user=user).update(email_alerts=choice)
    with django_capture_on_commit_callbacks(execute=True):
        notifications.send(account=ctx.account, title="Caixa com diferença", body="R$ 10,00 a menos.",
                           level=level, url="/caixa", recipient=user)
    assert len(mail.outbox) == sent
    if sent:
        assert mail.outbox[0].subject == "[Starrp] Caixa com diferença" and "/caixa" in mail.outbox[0].body
    assert Notification.all_objects.filter(recipient=user).count() == 1  # o aviso no sistema sai sempre


def test_usuario_escolhe_os_proprios_avisos_por_email(ctx):
    user = ctx.user("caixa1", "cashier")
    profile = UserProfile.all_objects.get(user=user)
    api = ctx.client(user)
    r = api.patch("/api/v1/me/", {"email_alerts": "all"}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["email_alerts"] == "all"
    profile.refresh_from_db()
    assert profile.email_alerts == "all"
    assert api.patch("/api/v1/me/", {"email_alerts": "tudo"}, format="json").status_code == 400
    # Só a preferência: o acesso não muda por aqui.
    api.patch("/api/v1/me/", {"email_alerts": "off", "all_stores": True, "role": "admin"}, format="json")
    profile.refresh_from_db()
    assert profile.email_alerts == "off" and profile.all_stores is False
