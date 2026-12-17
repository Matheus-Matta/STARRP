"""Cadastro pelo site: a conta nasce pronta para vender (como `create_account`) e no plano de teste grátis."""
import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from starrp.models import Plan, Subscription
from starrp.models.platform import TRIAL_DAYS, TRIAL_PLAN
from starrp.services.provisioning import create_account

User = get_user_model()


TRIAL = {
    "name": "Teste grátis 7 dias",
    "description": "Tudo liberado por 7 dias, sem cartão. Depois, escolha um plano para continuar.",
    "features": "Todos os módulos\nSem limite de cadastros\n7 dias grátis", "monthly_price": 0, "trial_days": TRIAL_DAYS,
    "modules": ["*"], "max_stores": 0, "max_users": 0, "max_products": 0, "max_customers": 0,
    # Consumo pago (IA e consultas) com teto: o cadastro é aberto ao público.
    "cosmos_daily_tokens": 0, "cosmos_weekly_tokens": 0, "cosmos_monthly_tokens": 200_000,
    "price_monthly_requests": 100, "seo_monthly_requests": 100, "is_active": True, "is_public": False, "sort_order": 0,
}


def username_from_email(email):
    """O cadastro não pede usuário: nasce da parte antes do @ do e-mail (só os caracteres que o usuário aceita),
    com número no fim se já existir. A pessoa entra pelo e-mail; o usuário fica para quem preferir."""
    base = re.sub(r"[^\w.+-]", "", email.split("@", 1)[0].lower())[:140] or "admin"
    base = base if len(base) >= 3 else f"{base}{'0' * (3 - len(base))}"
    candidate, n = base, 1
    while User.objects.filter(username__iexact=candidate).exists():
        n += 1
        candidate = f"{base}{n}"
    return candidate


def trial_plan():
    """O plano do cadastro (a migração 0017 cria o mesmo). Desativado no admin: o cadastro segue sem plano, e a
    conta fica com os 7 dias da própria conta."""
    plan, _ = Plan.objects.get_or_create(code=TRIAL_PLAN, defaults=TRIAL)
    return plan if plan.is_active else None


@transaction.atomic
def register(*, company, name, email, username, password, document="", phone=""):
    account, store, user = create_account(name=company, admin_username=username, admin_password=password,
                                          admin_email=email, document=document)
    first, _, last = name.strip().partition(" ")
    user.first_name, user.last_name = first[:150], last[:150]
    user.save(update_fields=["first_name", "last_name"])
    account.email, account.phone = email, phone
    account.save(update_fields=["email", "phone", "updated_at"])
    plan = trial_plan()
    if plan is not None:
        ends = timezone.now() + timedelta(days=plan.trial_days or TRIAL_DAYS)
        Subscription.objects.create(account=account, plan=plan, status=Subscription.Status.TRIAL, trial_ends_at=ends)
        account.trial_ends_at = ends
        account.save(update_fields=["trial_ends_at", "updated_at"])
        account.refresh_from_db()
    return account, user
