"""A pesquisa da equipe: preços de concorrentes informados na tela ou por planilha (`services/imports/`).

Cada preço salvo recalcula o processo do produto sem consultar nenhuma fonte externa.
"""
from starrp.services.market import tracker


def recalculate(variants):
    """Refaz a conta destes produtos com os preços da equipe (conta com o rastreamento ligado)."""
    for variant in variants:
        if variant.account.price_tracking_enabled:
            tracker.check_variant(variant, fresh={"manual"})
