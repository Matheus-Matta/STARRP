"""setup_inicial: pergunta passo a passo, cria a primeira conta com tudo liberado e nunca roda duas vezes."""
import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError

from starrp.models import Account, Store, UserProfile
from starrp.models.platform import Module

SENHA = "Starrp-Primeira-Senha-2026"


def _answers(monkeypatch, inputs, passwords):
    inputs, passwords = iter(inputs), iter(passwords)
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(passwords))


@pytest.mark.django_db
def test_cria_conta_com_todos_os_modulos_e_o_admin(monkeypatch):
    _answers(
        monkeypatch,
        # empresa, documento (inválido e depois válido), loja (padrão), usuário (padrão), e-mail, superusuário, confirma
        ["Star Comércio", "123", "12.345.678/0001-95", "", "", "Dono@Star.com", "", "s"],
        ["123", SENHA, SENHA],  # a fraca é recusada e pede de novo
    )
    call_command("setup_inicial")

    account = Account.objects.get()
    assert account.name == "Star Comércio" and account.document == "12345678000195"
    assert set(account.extra_modules) == {m.value for m in Module if m != Module.BASE}
    assert Store.all_objects.get(account=account).name == "Star Comércio"
    user = get_user_model().objects.get(username="admin")
    assert user.email == "dono@star.com" and user.check_password(SENHA)
    assert user.is_superuser and user.is_staff
    assert UserProfile.all_objects.get(user=user, account=account).role.code == "admin"


@pytest.mark.django_db
def test_sem_superusuario_quando_recusado(monkeypatch):
    _answers(monkeypatch, ["Loja X", "", "Matriz", "gerente", "g@x.com", "n", "sim"], [SENHA, SENHA])
    call_command("setup_inicial")
    user = get_user_model().objects.get(username="gerente")
    assert not user.is_superuser and not user.is_staff
    assert Store.all_objects.get().name == "Matriz"


@pytest.mark.django_db
def test_sem_confirmar_nada_e_criado(monkeypatch):
    _answers(monkeypatch, ["Loja X", "", "", "", "a@x.com", "", ""], [SENHA, SENHA])
    with pytest.raises(CommandError, match="Nada foi criado"):
        call_command("setup_inicial")
    assert not Account.objects.exists() and not get_user_model().objects.exists()


def test_so_roda_uma_vez(ctx, monkeypatch):
    def never(prompt=""):
        raise AssertionError("não devia perguntar nada")

    monkeypatch.setattr("builtins.input", never)
    with pytest.raises(CommandError, match="só roda uma vez"):
        call_command("setup_inicial")
    assert Account.objects.count() == 1
