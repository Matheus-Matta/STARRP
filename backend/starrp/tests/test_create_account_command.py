"""Comando `create_account`: `--superuser` liga as duas marcas do /admin/ (superusuário + is_staff) e, sem
`--password`, a senha é perguntada e validada."""
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError

pytestmark = pytest.mark.django_db


def test_superuser_liga_superusuario_e_equipe():
    call_command("create_account", "Suporte", "--admin", "suporte", "--password", "Senha-forte-123", "--superuser")
    user = get_user_model().objects.get(username="suporte")
    assert user.is_superuser and user.is_staff and user.check_password("Senha-forte-123")


def test_sem_superuser_nao_entra_no_admin():
    call_command("create_account", "Loja", "--admin", "maria", "--password", "Senha-forte-123")
    user = get_user_model().objects.get(username="maria")
    assert not user.is_superuser and not user.is_staff


def test_sem_password_pergunta_e_valida():
    answers = iter(["123", "123", "Senha-forte-123", "outra-coisa", "Senha-forte-123", "Senha-forte-123"])
    with mock.patch("getpass.getpass", lambda prompt="": next(answers)):
        call_command("create_account", "Loja", "--admin", "bia")
    assert get_user_model().objects.get(username="bia").check_password("Senha-forte-123")

    with mock.patch("getpass.getpass", lambda prompt="": "1"), pytest.raises(CommandError):
        call_command("create_account", "Outra", "--admin", "caio")
    assert not get_user_model().objects.filter(username="caio").exists()
