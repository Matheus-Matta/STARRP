"""Fidelidade: o programa da conta (cashback e pontos), o extrato de pontos e os textos das mensagens ao cliente.

- `LoyaltyProgram`: UM por conta (o cliente é o mesmo em todas as filiais). Nasce desligado.
- O cashback entra na carteira do cliente (`CustomerCredit`, com validade) e se usa no PDV pela forma "Vale-troca".
- `CustomerPoints`: extrato dos pontos, no mesmo formato da carteira (o saldo é a soma das linhas). Trocar pontos gera
  crédito na carteira.
- `MessageTemplate`: o texto que a conta editou para uma mensagem; sem linha, vale o padrão
  (`services/message_templates.py`).
"""
from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from starrp.models.base import MoneyField, PercentField, TenantModel, alive


def default_reminder_days():
    return [7, 5, 3]


class LoyaltyProgram(TenantModel):
    MAX_DAYS = 3650

    # Cashback
    cashback_enabled = models.BooleanField(default=False)
    cashback_percent = PercentField(default=Decimal("5"), help_text="% da compra que volta como crédito.")
    cashback_tiers = models.JSONField(
        default=list, blank=True, help_text='% por valor da compra: [{"min": "200.00", "percent": "7.00"}].')
    cashback_methods = models.JSONField(
        default=dict, blank=True, help_text="% próprio por forma de pagamento {id: %}. Sem a forma: vale o da compra.")
    cashback_min_sale = MoneyField(help_text="Compra mínima para ganhar. 0 = qualquer valor.")
    cashback_max_amount = MoneyField(help_text="Teto por compra. 0 = sem teto.")
    cashback_days = models.PositiveSmallIntegerField(default=60, validators=[MaxValueValidator(MAX_DAYS)],
                                                     help_text="Validade em dias. 0 = não vence.")
    # Pontos
    points_enabled = models.BooleanField(default=False)
    points_spend = MoneyField(default=Decimal("1.00"), validators=[MinValueValidator(Decimal("0.01"))],
                              help_text="R$ gastos para ganhar 1 ponto.")
    points_skip_methods = models.JSONField(default=list, blank=True, help_text="Formas de pagamento que não pontuam.")
    points_days = models.PositiveSmallIntegerField(default=365, validators=[MaxValueValidator(MAX_DAYS)],
                                                   help_text="Validade dos pontos em dias. 0 = não vencem.")
    points_block = models.PositiveIntegerField(default=100, validators=[MinValueValidator(1)],
                                               help_text="Pontos de cada troca (a troca é em múltiplos disto).")
    points_value = MoneyField(default=Decimal("5.00"), help_text="Crédito que cada troca gera.")
    points_credit_days = models.PositiveSmallIntegerField(default=60, validators=[MaxValueValidator(MAX_DAYS)],
                                                          help_text="Validade do crédito trocado. 0 = não vence.")
    # Crédito de devolução e concedido à mão
    credit_days = models.PositiveSmallIntegerField(
        default=0, validators=[MaxValueValidator(MAX_DAYS)],
        help_text="Validade padrão do crédito de devolução e do concedido à mão. 0 = não vence.")
    # Mensagens automáticas (o canal e a ação se ligam em Integrações)
    reminder_days = models.JSONField(default=default_reminder_days, blank=True,
                                     help_text="Quantos dias antes do vencimento lembrar o cliente.")
    winback_days = models.PositiveSmallIntegerField(default=45, validators=[MinValueValidator(1), MaxValueValidator(730)],
                                                    help_text="Dias sem comprar até a mensagem de retorno.")
    # Desde quando cada programa vale: corrigir o pagamento de uma venda anterior não gera benefício.
    cashback_since = models.DateTimeField(null=True, blank=True)
    points_since = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["account"], condition=alive(), name="uniq_loyalty_program")]

    def __str__(self):
        return "Programa de fidelidade"


class CustomerPoints(TenantModel):
    """Extrato dos pontos: positivo = ganhou; negativo = trocou, estornou ou expirou."""

    class Kind(models.TextChoices):
        EARN = "earn", "Compra"
        REDEEM = "redeem", "Troca por crédito"
        EXPIRATION = "expiration", "Expiração"

    customer = models.ForeignKey("starrp.Customer", related_name="points", on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    amount = models.IntegerField(help_text="Positivo = ganhou; negativo = saiu.")
    sale = models.ForeignKey("starrp.Sale", null=True, blank=True, related_name="loyalty_points", on_delete=models.PROTECT)
    expires_at = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["customer", "created_at"], name="points_customer_idx")]

    def __str__(self):
        return f"{self.amount:+d} pontos"


class MessageTemplate(TenantModel):
    purpose = models.CharField(max_length=40)
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField(max_length=12000)  # formatado pelo editor (HTML) ocupa mais que o texto
    button = models.CharField(max_length=40, blank=True, help_text="Texto do botão do link no e-mail.")
    footer = models.TextField(max_length=600, blank=True)
    # O desenho do e-mail. Vazio = o padrão do Starrp (`message_templates.HTML` e `CSS`), que pode melhorar sem mexer na conta.
    html = models.TextField(max_length=40000, blank=True)
    css = models.TextField(max_length=20000, blank=True)

    class Meta:
        ordering = ["purpose"]
        constraints = [models.UniqueConstraint(fields=["account", "purpose"], condition=alive(), name="uniq_message_template")]

    def __str__(self):
        return self.purpose
