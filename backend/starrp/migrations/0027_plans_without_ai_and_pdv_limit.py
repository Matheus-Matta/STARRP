"""Planos de venda revistos (pedido do usuário, 2026-12-14):

- PDV não tem limite próprio: são tantos terminais quanto usuários (3 usuários = 3 PDVs). O campo `max_terminals`
  sai do plano; `services/plans.py` confere o terminal pelo `max_users`.
- Precificação, Analítico de SEO e Cosmos (IA, inclusive a organização do estoque) não entram em plano nenhum: são
  adicionais com preço sob consulta, liberados por conta no admin (`Account.extra_modules`). Saem dos módulos e dos
  textos da landing.
- Preços: Básico R$ 350 (3 usuários = 3 PDVs iniciais); Profissional e Business seguem a mesma proporção
  (×2,92): R$ 729,90 e R$ 1.749,90. Anual = 10× o mensal.

Atualiza só os três planos pelo código (os outros, e o Master/teste, ficam como estão).
"""
from decimal import Decimal

from django.db import migrations

AI_MODULES = {"cosmos", "pricing", "seo"}

PLANS = {
    "basico": {
        "monthly_price": Decimal("350.00"), "yearly_price": Decimal("3500.00"),
        "features": "1 loja\nAté 3 usuários, um PDV para cada\nPDV com NFC-e e NF-e\nEstoque e compras\n"
                    "Financeiro e caixa\nTarefas da equipe",
    },
    "profissional": {
        "monthly_price": Decimal("729.90"), "yearly_price": Decimal("7299.00"),
        "description": "O mais completo para crescer: orçamentos, ordens de serviço, NF-e de entrada automática e RH, "
                       "para até 3 lojas.",
        "features": "Até 3 lojas\nAté 10 usuários, um PDV para cada\nTudo do Básico\n"
                    "Orçamentos com aprovação do cliente\nOrdens de serviço\nNF-e de entrada automática\n"
                    "RH: funcionários, férias e recrutamento\nPatrimônio",
    },
    "business": {
        "monthly_price": Decimal("1749.90"), "yearly_price": Decimal("17499.00"),
        "description": "Para redes e empresas grandes: lojas, usuários e PDVs sem limite e loja funcionando sem "
                       "internet.",
        "features": "Lojas, usuários e PDVs sem limite\nTudo do Profissional\n"
                    "Servidor local (loja funcionando sem internet)",
    },
}


def revise_plans(apps, schema_editor):
    Plan = apps.get_model("starrp", "Plan")
    for code, data in PLANS.items():
        plan = Plan.objects.filter(code=code).first()
        if plan is None:
            continue
        for field, value in data.items():
            setattr(plan, field, value)
        plan.modules = [m for m in plan.modules or [] if m not in AI_MODULES]
        plan.save()


class Migration(migrations.Migration):

    dependencies = [
        ("starrp", "0026_fiscal_mei"),
    ]

    operations = [
        migrations.RunPython(revise_plans, migrations.RunPython.noop),
        migrations.RemoveField(model_name="plan", name="max_terminals"),
        migrations.RemoveField(model_name="historicalplan", name="max_terminals"),
    ]
