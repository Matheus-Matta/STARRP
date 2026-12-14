"""Os três planos de venda da landing page: Básico (a porta de entrada), Profissional (o foco da venda, card em
destaque) e Business (redes e empresas grandes).

Só CRIA (get_or_create pelo código): se o superusuário já mudou preço, módulo ou limite no admin, rodar de novo
não desfaz. Os módulos ficam listados um a um (nada de "*"): módulo novo que vier depois entra no plano só por
decisão no admin. Limites: 0 = sem limite. Os de consumo (Cosmos, preço, SEO) vão para a conta quando ela entra no
plano (services/plans.apply_plan) e têm teto mesmo onde o módulo não vem, para a cortesia (módulo extra) não sair
sem limite.
"""
from django.db import migrations

PLANS = {
    "basico": {
        "name": "Básico",
        "description": "Para a loja que está começando: vender, emitir nota e controlar estoque e caixa num lugar só.",
        "features": "1 loja e 1 PDV\nAté 3 usuários\nPDV com NFC-e e NF-e\nEstoque e compras\nFinanceiro e caixa\n"
                    "Tarefas da equipe",
        "monthly_price": "119.90", "yearly_price": "1199.00", "trial_days": 7,
        "modules": ["stock", "finance", "boards"],
        "max_stores": 1, "max_users": 3, "max_terminals": 1, "max_products": 2000, "max_customers": 0,
        "cosmos_daily_tokens": 0, "cosmos_weekly_tokens": 0, "cosmos_monthly_tokens": 100_000,
        "price_monthly_requests": 50, "seo_monthly_requests": 50,
        "is_active": True, "is_public": True, "is_featured": False, "sort_order": 1,
    },
    "profissional": {
        "name": "Profissional",
        "description": "O mais completo para crescer: assistente de IA, ordens de serviço, orçamentos e RH, "
                       "para até 3 lojas.",
        "features": "Até 3 lojas e 5 PDVs\nAté 10 usuários\nTudo do Básico\nCosmos, o assistente de IA\n"
                    "Orçamentos com aprovação do cliente\nOrdens de serviço\nNF-e de entrada automática\n"
                    "RH: funcionários, férias e recrutamento\nPatrimônio",
        "monthly_price": "249.90", "yearly_price": "2499.00", "trial_days": 7,
        "modules": ["stock", "finance", "boards", "cosmos", "proposals", "service_orders", "inbound_nfe", "hr",
                    "assets"],
        "max_stores": 3, "max_users": 10, "max_terminals": 5, "max_products": 0, "max_customers": 0,
        "cosmos_daily_tokens": 0, "cosmos_weekly_tokens": 0, "cosmos_monthly_tokens": 1_000_000,
        "price_monthly_requests": 100, "seo_monthly_requests": 100,
        "is_active": True, "is_public": True, "is_featured": True, "sort_order": 2,
    },
    "business": {
        "name": "Business",
        "description": "Para redes e empresas grandes: lojas e usuários sem limite, loja offline e inteligência "
                       "de preço e de SEO.",
        "features": "Lojas, PDVs e usuários sem limite\nTudo do Profissional\nPrecificação: seu preço × mercado\n"
                    "Analítico de SEO\nServidor local (loja funcionando sem internet)\nMais IA por mês",
        "monthly_price": "599.90", "yearly_price": "5999.00", "trial_days": 7,
        "modules": ["stock", "finance", "boards", "cosmos", "proposals", "service_orders", "inbound_nfe", "hr",
                    "assets", "pricing", "seo", "sync"],
        "max_stores": 0, "max_users": 0, "max_terminals": 0, "max_products": 0, "max_customers": 0,
        "cosmos_daily_tokens": 0, "cosmos_weekly_tokens": 0, "cosmos_monthly_tokens": 5_000_000,
        "price_monthly_requests": 2000, "seo_monthly_requests": 2000,
        "is_active": True, "is_public": True, "is_featured": False, "sort_order": 3,
    },
}


def create_plans(apps, schema_editor):
    Plan = apps.get_model("starrp", "Plan")
    for code, data in PLANS.items():
        Plan.objects.get_or_create(code=code, defaults=data)
    # Um card em destaque só: o Profissional (só se nenhum outro já foi escolhido no admin).
    if not Plan.objects.filter(is_featured=True).exclude(code__in=PLANS).exists():
        Plan.objects.filter(code__in=PLANS).exclude(code="profissional").update(is_featured=False)


def drop_plans(apps, schema_editor):
    """Desfaz só o que ninguém assinou (plano com assinatura fica)."""
    Plan = apps.get_model("starrp", "Plan")
    Plan.objects.filter(code__in=PLANS, subscriptions__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("starrp", "0023_board_managers_column_color"),
    ]

    operations = [
        migrations.RunPython(create_plans, drop_plans),
    ]
