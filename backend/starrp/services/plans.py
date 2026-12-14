"""Plano da conta: limites de cadastro e o que muda quando a conta troca de plano.

- Limites (`LIMITS`): filiais, usuários ativos, terminais (= o limite de usuários), produtos e clientes. Conferidos ao CRIAR, por sinal
  (`signals.py`): vale para a tela, a importação, o PDV e a Cosmos do mesmo jeito. 0 = sem limite. Conta sem
  assinatura (suporte, testes, piloto) não tem limite.
- Trocar de plano (`apply_plan`): os módulos já seguem o plano sozinhos (`Account.active_modules`); os limites de
  consumo (tokens da Cosmos, consultas de preço e de SEO) são copiados do plano para a conta, e o suporte ainda
  ajusta a conta depois.
"""
from starrp.core.errors import LimitReached

# tipo -> (campo do plano, rótulo no aviso, como contar o que a conta já tem)
LIMITS = {
    "store": ("max_stores", "filiais"),
    "user": ("max_users", "usuários ativos"),
    # PDV não tem limite próprio: um terminal por usuário do plano (3 usuários = 3 PDVs no máximo).
    "terminal": ("max_users", "terminais (PDV), um por usuário"),
    "product": ("max_products", "produtos"),
    "customer": ("max_customers", "clientes"),
}
# O que o plano leva para a conta ao entrar nele.
COPIED = ("cosmos_daily_tokens", "cosmos_weekly_tokens", "cosmos_monthly_tokens", "price_monthly_requests",
          "seo_monthly_requests")


def plan_of(account):
    subscription = getattr(account, "subscription", None) if account is not None else None
    return subscription.plan if subscription is not None and subscription.plan_id else None


def limit(account, kind):
    plan = plan_of(account)
    return getattr(plan, LIMITS[kind][0]) if plan is not None else 0


def count(account_id, kind):
    from starrp.models import Customer, Product, Store, Terminal, UserProfile

    if kind == "user":
        return UserProfile.all_objects.filter(account_id=account_id, deleted_at__isnull=True, is_active=True,
                                              user__is_active=True).count()
    model = {"store": Store, "terminal": Terminal, "product": Product, "customer": Customer}[kind]
    return model.all_objects.filter(account_id=account_id, deleted_at__isnull=True).count()


def check(account, kind, adding=1):
    """Barra a criação que passaria do limite do plano."""
    top = limit(account, kind)
    if top and count(account.pk, kind) + adding > top:
        plan = plan_of(account)
        raise LimitReached(f"O plano {plan.name} permite até {top} {LIMITS[kind][1]}. "
                           "Fale com o suporte para mudar de plano.", code="plan_limit")


def usage(account):
    """Quanto a conta usa de cada limite (para a tela de configurações e o admin)."""
    plan = plan_of(account)
    return [{"kind": kind, "label": label, "used": count(account.pk, kind),
             "limit": getattr(plan, field) if plan else 0} for kind, (field, label) in LIMITS.items()]


def apply_plan(account, plan):
    """Leva os limites de consumo do plano para a conta (os módulos já seguem o plano). O histórico da conta
    (simple_history) guarda o antes e o depois."""
    changed = [field for field in COPIED if getattr(account, field) != getattr(plan, field)]
    for field in changed:
        setattr(account, field, getattr(plan, field))
    if changed:
        account.save(update_fields=[*changed, "updated_at"])
    return changed


MASTER = {
    "name": "Master", "description": "Libera tudo: todos os módulos e sem limites. Só para a conta do suporte.",
    "monthly_price": 0, "modules": ["*"], "max_stores": 0, "max_users": 0, "max_products": 0,
    "max_customers": 0, "cosmos_daily_tokens": 0, "cosmos_weekly_tokens": 0, "cosmos_monthly_tokens": 0,
    "price_monthly_requests": 0, "seo_monthly_requests": 0, "is_active": True, "is_public": False, "sort_order": 999,
}


def ensure_master():
    """O plano Master (a migração 0011 cria o mesmo): todos os módulos, sem limites, fora da landing page."""
    from starrp.models import Plan

    return Plan.objects.update_or_create(code="master", defaults=MASTER)[0]
