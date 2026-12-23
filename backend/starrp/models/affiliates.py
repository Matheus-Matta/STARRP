"""Afiliados: quem indica clientes e ganha comissão sobre o que eles compram (módulo `affiliates`).

- `Affiliate`: o cadastro, com o código digitado no PDV, os percentuais e os prazos. Pode ter um LOGIN próprio
  (`user`, perfil de acesso fixo `affiliate`): ele entra e vê só o painel dele e, com o módulo de orçamentos, os
  orçamentos e clientes dele. Sem login, é só um nome para a loja acompanhar e pagar.
- Uma venda é do afiliado por três caminhos (`services/affiliates.py`): o campo na venda (escolhido ou pelo código),
  o orçamento que ele fez, ou o cliente que ele indicou (`Customer.affiliate`, dentro do prazo `customer_days`).
- `AffiliateCommission`: uma linha por venda concluída ou por baixa de mensalidade/título de orçamento. Nasce
  "a liberar" até `available_on` (o prazo de garantia); depois disso entra no próximo pagamento. Cancelamento,
  devolução e baixa desfeita geram linha negativa (nada se apaga). O pagamento é UMA saída no financeiro.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator
from django.db import models

from starrp.models.base import MoneyField, PercentField, StoreModel, TenantModel, alive
from starrp.models.partners import PersonType


class Affiliate(TenantModel):
    MAX_DAYS = 3650

    # Pessoa física (CPF) ou jurídica (CNPJ: empresa, MEI, agência que indica clientes).
    person_type = models.CharField(max_length=1, choices=PersonType.choices, default=PersonType.INDIVIDUAL)
    name = models.CharField(max_length=160, help_text="Nome ou nome fantasia.")
    legal_name = models.CharField(max_length=180, blank=True, help_text="Razão social (pessoa jurídica).")
    code = models.CharField(max_length=20, help_text="Digitado no PDV (ex.: JOAO10). Letras e números.")
    document = models.CharField(max_length=18, blank=True, help_text="CPF ou CNPJ, conforme o tipo (para o pagamento).")
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=32, blank=True)
    pix_key = models.CharField(max_length=140, blank=True, help_text="Chave Pix para o pagamento.")
    store = models.ForeignKey("starrp.Store", related_name="affiliates", on_delete=models.PROTECT,
                              help_text="Filial do afiliado: a do login e dos orçamentos que ele faz.")
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, related_name="affiliate",
                                on_delete=models.SET_NULL, editable=False)
    sale_percent = PercentField(default=Decimal("5"), help_text="% sobre a venda de produtos (valor líquido).")
    recurring_percent = PercentField(default=Decimal("10"), help_text="% sobre cada mensalidade recebida.")
    recurring_months = models.PositiveSmallIntegerField(
        default=0, validators=[MaxValueValidator(600)], help_text="Por quantas mensalidades. 0 = enquanto durar.")
    customer_days = models.PositiveSmallIntegerField(
        default=365, validators=[MaxValueValidator(MAX_DAYS)],
        help_text="Por quantos dias o cliente indicado gera comissão. 0 = sempre.")
    hold_days = models.PositiveSmallIntegerField(
        default=7, validators=[MaxValueValidator(365)],
        help_text="Garantia: dias até a comissão ficar disponível (devolução nesse prazo anula).")
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["account", "code"], condition=alive(), name="uniq_affiliate_code"),
        ]

    def __str__(self):
        return f"{self.name} ({self.code})"


class AffiliateCommission(StoreModel):
    class Kind(models.TextChoices):
        SALE = "sale", "Venda"
        RECURRING = "recurring", "Mensalidade"
        PROPOSAL = "proposal", "Orçamento"

    class Status(models.TextChoices):
        PENDING = "pending", "A pagar"
        PAID = "paid", "Paga"
        CANCELLED = "cancelled", "Cancelada"

    affiliate = models.ForeignKey(Affiliate, related_name="commissions", on_delete=models.PROTECT)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    description = models.CharField(max_length=255)
    customer = models.ForeignKey("starrp.Customer", null=True, blank=True, related_name="+", on_delete=models.SET_NULL)
    sale = models.ForeignKey("starrp.Sale", null=True, blank=True, related_name="affiliate_commissions",
                             on_delete=models.CASCADE)
    sale_return = models.ForeignKey("starrp.SaleReturn", null=True, blank=True, related_name="+",
                                    on_delete=models.CASCADE)
    settlement = models.ForeignKey("starrp.InstallmentSettlement", null=True, blank=True, related_name="+",
                                   on_delete=models.CASCADE)
    reversal_of = models.ForeignKey("self", null=True, blank=True, related_name="reversals", on_delete=models.CASCADE)
    base_amount = MoneyField()
    rate = PercentField()
    amount = MoneyField(help_text="Negativo quando estorno.")
    available_on = models.DateField(db_index=True, help_text="Depois desta data entra no pagamento.")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    payout = models.ForeignKey("starrp.FinancialTransaction", null=True, blank=True, related_name="affiliate_commissions",
                               on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["affiliate", "status", "available_on"])]
        constraints = [
            # Uma comissão por venda e uma por baixa (a conclusão repetida ou a tarefa rodando duas vezes não dobra).
            models.UniqueConstraint(fields=["sale"], name="uniq_affiliate_commission_sale",
                                    condition=models.Q(kind="sale", sale_return__isnull=True, reversal_of__isnull=True)),
            models.UniqueConstraint(fields=["settlement"], name="uniq_affiliate_commission_settlement",
                                    condition=models.Q(settlement__isnull=False, reversal_of__isnull=True)),
        ]

    def __str__(self):
        return self.description
