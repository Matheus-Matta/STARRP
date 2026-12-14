"""Cria uma conta pronta para vender (loja, depósito, caixa, formas de pagamento e o administrador).

    python manage.py create_account "Loja Centro" --admin maria --email maria@loja.com
    python manage.py create_account "Suporte" --admin suporte --superuser      # também entra no /admin/

Sem `--password`, a senha é perguntada (não fica no histórico do terminal). `--superuser` liga as duas marcas que o
painel técnico /admin/ exige: superusuário E equipe (`is_staff`).
"""
import getpass

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from starrp.models.platform import Module
from starrp.services.provisioning import create_account


class Command(BaseCommand):
    help = "Cria uma conta pronta para vender: loja, depósito, caixa, formas de pagamento e admin."

    def add_arguments(self, parser):
        parser.add_argument("name")
        parser.add_argument("--admin", required=True, help="Usuário administrador.")
        parser.add_argument("--password", default=None, help="Senha do admin (sem ela, é perguntada).")
        parser.add_argument("--email", default="")
        parser.add_argument("--store", default=None, help="Nome da primeira loja (padrão: nome da conta).")
        parser.add_argument("--document", default="")
        parser.add_argument("--all-modules", action="store_true",
                            help="Liga todos os módulos opcionais (conta de demonstração/teste).")
        parser.add_argument("--superuser", action="store_true",
                            help="O admin também entra no painel técnico /admin/ (superusuário + is_staff).")

    def handle(self, *args, **options):
        password = options["password"] or self._ask_password(options["admin"], options["email"])
        with transaction.atomic():
            account, store, user = create_account(
                name=options["name"], admin_username=options["admin"], admin_password=password,
                admin_email=options["email"], store_name=options["store"], document=options["document"],
            )
            if options["all_modules"]:
                account.extra_modules = [m.value for m in Module if m != Module.BASE]
                account.save(update_fields=["extra_modules", "updated_at"])
            if options["superuser"]:
                user.is_staff = user.is_superuser = True
                user.save(update_fields=["is_staff", "is_superuser"])
        extra = " (superusuário: entra no /admin/)" if options["superuser"] else ""
        self.stdout.write(self.style.SUCCESS(f"Conta {account.slug} ({account.id}), loja {store.id}, admin {user}{extra}."))

    def _ask_password(self, username, email):
        from django.contrib.auth import get_user_model

        probe = get_user_model()(username=username, email=email)
        for _ in range(3):
            try:
                first = getpass.getpass("Senha do admin: ")
                second = getpass.getpass("Repita a senha: ")
            except (EOFError, KeyboardInterrupt):
                raise CommandError("Cancelado (rode num terminal interativo ou passe --password).") from None
            if first != second:
                self.stderr.write("   as senhas não conferem.")
                continue
            try:
                password_validation.validate_password(first, probe)
            except ValidationError as error:
                self.stderr.write("   " + " ".join(error.messages))
                continue
            return first
        raise CommandError("Senha não definida.")
