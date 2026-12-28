"""Conta master: lead ou inscrição nova do site por e-mail (ação ligada só no admin do Django) e a tela da conta
no admin (conta nova só com o essencial; a completa em seções)."""
import pytest
from django.core import mail

from starrp.models import MasterAction, UserProfile
from starrp.tests.test_security_public_site import LEAD, SITE, _post, key  # noqa: F401 — fixture


def _master(ctx, actions=(MasterAction.LEAD_EMAIL,), emails=""):
    ctx.account.is_master, ctx.account.master_actions, ctx.account.master_lead_emails = True, list(actions), emails
    ctx.account.save()


def _send(key, data=LEAD, django_capture_on_commit_callbacks=None):  # noqa: F811
    with django_capture_on_commit_callbacks(execute=True):
        assert _post(key, data).status_code == 201


def test_lead_vai_por_email_com_os_dados_para_os_emails_do_admin(key, ctx, django_capture_on_commit_callbacks):  # noqa: F811
    _master(ctx, emails="vendas@starrp.com.br, Comercial@starrp.com.br\nvendas@starrp.com.br")
    _send(key, django_capture_on_commit_callbacks=django_capture_on_commit_callbacks)
    assert len(mail.outbox) == 1
    sent = mail.outbox[0]
    assert sent.subject == "[Starrp] Novo lead pelo site: Maria Lima"
    assert sent.to == ["vendas@starrp.com.br", "comercial@starrp.com.br"] and sent.reply_to == ["maria@loja.com.br"]
    for text in ("E-mail: maria@loja.com.br", "Telefone: (11) 99999-0000", "Plano de interesse: Profissional",
                 "Formulário: demonstracao", "Mensagem: Quero ver o PDV", "segmento: moda", "LGPD): sim",
                 f"Página: {SITE}/precos", "Campanha: google"):
        assert text in sent.body, text


def test_sem_emails_no_admin_vai_para_os_administradores_da_master(key, ctx, django_capture_on_commit_callbacks):  # noqa: F811
    _master(ctx)
    admin = ctx.user("dono-master", "admin")
    admin.email = "dono@starrp.com.br"
    admin.save(update_fields=["email"])
    cashier = ctx.user("caixa-master", "cashier")
    cashier.email = "caixa@starrp.com.br"
    cashier.save(update_fields=["email"])
    _send(key, {"kind": "signup", "form": "newsletter", "name": "João", "email": "joao@x.com"},
          django_capture_on_commit_callbacks)
    assert len(mail.outbox) == 1
    assert "dono@starrp.com.br" in mail.outbox[0].to and "caixa@starrp.com.br" not in mail.outbox[0].to
    assert mail.outbox[0].subject == "[Starrp] Nova inscrição pelo site: João"


def test_acao_desligada_nao_manda_email_e_o_sino_continua(key, ctx, django_capture_on_commit_callbacks):  # noqa: F811
    _master(ctx, actions=(), emails="vendas@starrp.com.br")
    _send(key, django_capture_on_commit_callbacks=django_capture_on_commit_callbacks)
    assert mail.outbox == []


def test_quem_recebe_todos_os_avisos_nao_ganha_o_lead_repetido(key, ctx, django_capture_on_commit_callbacks):  # noqa: F811
    _master(ctx)
    admin = ctx.user("dono-todos", "admin")
    admin.email = "dono@starrp.com.br"
    admin.save(update_fields=["email"])
    UserProfile.all_objects.filter(user=admin).update(email_alerts="all")
    _send(key, django_capture_on_commit_callbacks=django_capture_on_commit_callbacks)
    assert [m.subject for m in mail.outbox] == ["[Starrp] Novo lead pelo site: Maria Lima"]


def test_smtp_fora_do_ar_nao_derruba_o_formulario(key, ctx, monkeypatch, django_capture_on_commit_callbacks):  # noqa: F811
    from django.core.mail import EmailMessage

    _master(ctx, emails="vendas@starrp.com.br")
    monkeypatch.setattr(EmailMessage, "send", lambda self, *a, **k: (_ for _ in ()).throw(OSError("smtp")))
    _send(key, django_capture_on_commit_callbacks=django_capture_on_commit_callbacks)


# ── Admin da conta ───────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def root(client, django_user_model):
    user = django_user_model.objects.create_superuser("root-master", "root-master@x.com", "x")
    client.force_login(user)
    return client


def test_conta_nova_no_admin_so_pede_o_essencial(root):
    html = root.get("/admin/starrp/account/add/").content.decode()
    for name in ("name", "slug", "document", "email", "phone", "trial_ends_at_0"):
        assert f'name="{name}"' in html, name
    for name in ("cosmos_daily_tokens", "price_sources", "seo_monthly_requests", "master_actions", "timezone"):
        assert f'name="{name}"' not in html, name


def test_conta_nova_pelo_admin_grava_com_o_padrao(root):
    from starrp.models import Account

    page = root.get("/admin/starrp/account/add/")
    form = page.context["adminform"].form
    data = {"name": "Loja Nova", "slug": "loja-nova", "status": "active", "document": "", "email": "", "phone": "",
            "trial_ends_at_0": "", "trial_ends_at_1": ""}
    for formset in page.context["inline_admin_formsets"]:
        mgmt = formset.formset.management_form
        for field in mgmt:
            data[f"{mgmt.prefix}-{field.name}"] = field.value() if field.value() is not None else ""
    assert form is not None
    saved = root.post("/admin/starrp/account/add/", data)
    assert saved.status_code == 302, saved.context["adminform"].form.errors
    account = Account.objects.get(slug="loja-nova")
    assert account.trial_ends_at is not None and account.timezone == "America/Sao_Paulo"
    assert account.price_sources and account.cosmos_monthly_tokens == 1_000_000


def test_conta_completa_em_secoes_e_liga_o_lead_por_email_sem_filial(root, ctx):
    from starrp.tests.test_market import _admin_post_data

    url = f"/admin/starrp/account/{ctx.account.pk}/change/"
    page = root.get(url)
    html = page.content.decode()
    for title in ("Empresa", "Plano e módulos", "Cosmos (IA)", "Precificação", "Analítico de SEO", "Conta master"):
        assert title in html, title
    data = _admin_post_data(page)
    data.update(is_master="on", master_actions=[MasterAction.LEAD_EMAIL], master_lead_emails="nao-e-email")
    assert root.post(url, data).status_code == 200  # volta com o erro do e-mail
    data["master_lead_emails"] = "vendas@starrp.com.br"
    saved = root.post(url, data)
    assert saved.status_code == 302, saved.context["adminform"].form.errors
    ctx.account.refresh_from_db()
    assert ctx.account.master_actions == ["lead_email"] and ctx.account.master_lead_emails == "vendas@starrp.com.br"
    # A mensalidade, sim, precisa da filial.
    data["master_actions"] = [MasterAction.SUBSCRIPTION_RECEIVABLE]
    assert root.post(url, data).status_code == 200
