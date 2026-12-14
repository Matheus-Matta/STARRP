"""Planos de venda, segunda revisão (pedido do usuário, 2026-12-14):

- Novo plano **Simples** (R$ 150) para começar: 1 loja, 1 usuário (= 1 PDV), só catálogo, estoque, PDV e notas
  fiscais — o módulo base (PDV, vendas, produtos, clientes, NFC-e/NF-e) mais o Estoque. Sem financeiro e tarefas.
- Preços acima de R$ 1 mil no meio (referência do usuário: cliente com 14 lojas e ~50 usuários paga R$ 10 mil):
  Básico R$ 490, Profissional R$ 1.190, Business R$ 2.490. Anual = 10× o mensal.
- Business deixa de ser ilimitado: até 5 filiais e 20 usuários (= 20 PDVs). Quem precisar de mais negocia.

Atualiza só estes planos pelo código; o Simples é criado (ou atualizado, se já existir).
"""
from decimal import Decimal

from django.db import migrations

SIMPLES = {
    "name": "Simples",
    "description": "Para começar: 1 loja, 1 usuário e 1 PDV, com catálogo, estoque e notas fiscais.",
    "features": "1 loja\n1 usuário e 1 PDV\nCatálogo de produtos\nEstoque\nPDV com NFC-e e NF-e",
    "monthly_price": Decimal("150.00"), "yearly_price": Decimal("1500.00"), "trial_days": 7,
    "modules": ["stock"],
    "max_stores": 1, "max_users": 1, "max_products": 2000, "max_customers": 0,
    # Teto do consumo para quando a IA vier como adicional (0 seria sem limite).
    "cosmos_daily_tokens": 0, "cosmos_weekly_tokens": 0, "cosmos_monthly_tokens": 100_000,
    "price_monthly_requests": 50, "seo_monthly_requests": 50,
    "is_active": True, "is_public": True, "is_featured": False, "sort_order": 0,
}

UPDATES = {
    "basico": {"monthly_price": Decimal("490.00"), "yearly_price": Decimal("4900.00")},
    "profissional": {"monthly_price": Decimal("1190.00"), "yearly_price": Decimal("11900.00")},
    "business": {
        "monthly_price": Decimal("2490.00"), "yearly_price": Decimal("24900.00"),
        "max_stores": 5, "max_users": 20,
        "description": "Para redes e empresas maiores: até 5 lojas e 20 usuários, com a loja funcionando sem internet.",
        "features": "Até 5 lojas\nAté 20 usuários, um PDV para cada\nTudo do Profissional\n"
                    "Servidor local (loja funcionando sem internet)",
    },
}


def revise_plans(apps, schema_editor):
    Plan = apps.get_model("starrp", "Plan")
    Plan.objects.update_or_create(code="simples", defaults=SIMPLES)
    for code, data in UPDATES.items():
        plan = Plan.objects.filter(code=code).first()
        if plan is None:
            continue
        for field, value in data.items():
            setattr(plan, field, value)
        plan.save()


def drop_simples(apps, schema_editor):
    """Desfaz só o Simples que ninguém assinou (os preços dos outros ficam: o admin acerta)."""
    apps.get_model("starrp", "Plan").objects.filter(code="simples", subscriptions__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("starrp", "0027_plans_without_ai_and_pdv_limit"),
    ]

    operations = [
        migrations.RunPython(revise_plans, drop_simples),
    ]
