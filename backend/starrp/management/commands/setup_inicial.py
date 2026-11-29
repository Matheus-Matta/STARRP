"""Configuração inicial do Starrp: a PRIMEIRA conta (com todos os módulos) e o usuário administrador.

    docker compose run --rm migrate python manage.py setup_inicial

Pergunta passo a passo (empresa, documento, loja, usuário, e-mail, senha) e só roda uma vez: com qualquer conta
já criada, recusa sem mexer em nada. Contas seguintes: `create_account`.
"""
import getpass
import re

from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction

from starrp.models import Account
from starrp.models.platform import Module
from starrp.services.provisioning import create_account

ALREADY_DONE = ("O Starrp já foi configurado (existe conta cadastrada): o setup inicial só roda uma vez. "
                "Para outra conta use `create_account`; para trocar a senha, `changepassword <usuário>`.")


class Command(BaseCommand):
    help = "Cria a primeira conta (todos os módulos liberados) e o administrador, perguntando passo a passo. Só uma vez."

    def handle(self, *args, **options):
        if Account.objects.exists():
            raise CommandError(ALREADY_DONE)
        try:
            data = self._ask_all()
        except (EOFError, KeyboardInterrupt):
            raise CommandError("Cancelado (rode num terminal interativo: docker compose run, sem -T).") from None

        self.stdout.write("\nResumo:")
        self.stdout.write(f"  Empresa (conta) ..... {data['name']}")
        self.stdout.write(f"  CNPJ/CPF ............ {data['document'] or '(depois, nas configurações)'}")
        self.stdout.write(f"  Primeira loja ....... {data['store']}")
        self.stdout.write(f"  Usuário admin ....... {data['username']}")
        self.stdout.write(f"  E-mail .............. {data['email']}")
        self.stdout.write(f"  Painel /admin/ ...... {'sim (superusuário)' if data['superuser'] else 'não'}")
        self.stdout.write("  Módulos ............. todos liberados")
        if not self._yes("\nCriar agora?", default=False):
            raise CommandError("Nada foi criado.")

        with transaction.atomic():
            # De novo aqui: alguém pode ter criado a conta enquanto as perguntas eram respondidas.
            if Account.objects.exists():
                raise CommandError(ALREADY_DONE)
            account, store, user = create_account(
                name=data["name"], admin_username=data["username"], admin_password=data["password"],
                admin_email=data["email"], store_name=data["store"], document=data["document"],
            )
            account.extra_modules = [m.value for m in Module if m != Module.BASE]
            account.save(update_fields=["extra_modules", "updated_at"])
            if data["superuser"]:
                user.is_staff = user.is_superuser = True
                user.save(update_fields=["is_staff", "is_superuser"])

        self.stdout.write(self.style.SUCCESS(
            f"\nPronto: conta “{account.name}”, loja “{store.name}” e o usuário “{user.username}”. "
            "Entre no sistema com ele."
        ))

    # ── perguntas ────────────────────────────────────────────────────────────────────────────────────────────
    def _ask_all(self):
        self.stdout.write("Configuração inicial do Starrp (Ctrl+C cancela, nada é criado antes da confirmação).\n")
        name = self._ask("1. Nome da empresa (conta)", check=self._max(150))
        document = self._ask("2. CNPJ ou CPF (só números; Enter = preencher depois)", required=False,
                             check=self._document)
        store = self._ask("3. Nome da primeira loja", default=name, check=self._max(150))
        username = self._ask("4. Usuário do administrador", default="admin", check=self._username)
        email = self._ask("5. E-mail do administrador (recuperação de senha)", check=self._email)
        password = self._password(username, email)
        superuser = self._yes("7. Liberar também o painel técnico /admin/ (superusuário)?", default=True)
        return {"name": name, "document": document, "store": store, "username": username, "email": email,
                "password": password, "superuser": superuser}

    def _ask(self, label, *, default="", required=True, check=None):
        suffix = f" [{default}]" if default else ""
        while True:
            value = input(f"{label}{suffix}: ").strip() or default
            if not value and required:
                self.stderr.write("   obrigatório.")
                continue
            if value and check:
                try:
                    value = check(value)
                except ValidationError as error:
                    self.stderr.write(f"   {' '.join(error.messages)}")
                    continue
            return value

    def _yes(self, label, *, default):
        hint = "[S/n]" if default else "[s/N]"
        while True:
            answer = input(f"{label} {hint}: ").strip().lower()
            if not answer:
                return default
            if answer in {"s", "sim", "y", "yes"}:
                return True
            if answer in {"n", "nao", "não", "no"}:
                return False
            self.stderr.write("   responda s ou n.")

    def _password(self, username, email):
        user = get_user_model()(username=username, email=email)
        while True:
            password = getpass.getpass("6. Senha do administrador (não aparece ao digitar): ")
            try:
                password_validation.validate_password(password, user)
            except ValidationError as error:
                self.stderr.write(f"   {' '.join(error.messages)}")
                continue
            if getpass.getpass("   Repita a senha: ") != password:
                self.stderr.write("   as senhas não conferem.")
                continue
            return password

    # ── validações ───────────────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _max(size):
        def check(value):
            if len(value) > size:
                raise ValidationError(f"no máximo {size} caracteres.")
            return value
        return check

    @staticmethod
    def _document(value):
        digits = re.sub(r"\D", "", value)
        if len(digits) not in (11, 14):
            raise ValidationError("CNPJ tem 14 números e CPF 11.")
        return digits

    @staticmethod
    def _username(value):
        UnicodeUsernameValidator()(value)
        if len(value) > 150:
            raise ValidationError("no máximo 150 caracteres.")
        if get_user_model().objects.filter(username__iexact=value).exists():
            raise ValidationError("esse usuário já existe.")
        return value

    @staticmethod
    def _email(value):
        validate_email(value)
        return value.lower()
