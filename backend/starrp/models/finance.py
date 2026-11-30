"""Financeiro: contas (caixa/banco), plano de contas, títulos e baixas.

Novo no Starrp. O desenho mínimo que um varejo precisa:
- `FinancialTitle` é a conta a pagar OU a receber (um documento);
- `Installment` são as parcelas dele (crediário 3x = 1 título, 3 parcelas);
- `FinancialTransaction` é o dinheiro que efetivamente se moveu numa conta
  (baixa de parcela, taxa da adquirente, transferência entre contas);
- `RecurringTitle` é o modelo de uma conta que se repete (mensalidade, aluguel):
  gera um título por mês, sozinho (`services.recurring`).

Conta de SÓCIO (`FinancialAccount.Kind.PARTNER`): o "bolso" de quem paga despesa da empresa
com o próprio dinheiro. A saída sai dela; o saldo negativo é o que a empresa deve a ele, e a
transferência do banco para ela é o reembolso. `partner_share` é a parte dele no resultado.

Crédito de cliente/fornecedor: um lançamento avulso com `customer`/`supplier` (pagamento extra,
adiantamento, o que passou do valor na baixa) fica como crédito da parte, e a baixa de uma
parcela pode usar esse crédito (`Installment.credit_used`) sem mexer em conta nenhuma.

O status do título e da parcela é derivado dos valores pagos, e gravado só
para filtrar rápido — quem grava é `services.finance`, nunca a view.
"""
from django.db import models

from starrp.models.base import (
    AutoCodeMixin, MoneyField, PercentField, StoreModel, TenantModel, alive, code_from, optional_store_fk, user_fk,
)


class FinancialAccount(TenantModel):
    store_lookup = "store"
    store_shared_when_null = True

    class Kind(models.TextChoices):
        CASH = "cash", "Caixa / cofre"
        BANK = "bank", "Conta bancária"
        ACQUIRER = "acquirer", "Adquirente de cartão"
        WALLET = "wallet", "Carteira digital"
        PARTNER = "partner", "Conta de reembolso"

    store = optional_store_fk()
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.BANK)
    bank_code = models.CharField(max_length=5, blank=True)
    agency = models.CharField(max_length=10, blank=True)
    account_number = models.CharField(max_length=20, blank=True)
    opening_balance = MoneyField()
    partner_share = PercentField(help_text="Conta de reembolso de sócio: % dele no resultado (divisão do lucro).")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["account", "name"], condition=alive(), name="uniq_financial_account"),
        ]

    def __str__(self):
        return self.name


class FinancialCategory(AutoCodeMixin, TenantModel):
    """Plano de contas (receitas e despesas), hierárquico."""

    class Kind(models.TextChoices):
        INCOME = "income", "Receita"
        EXPENSE = "expense", "Despesa"

    code = models.CharField(max_length=20, blank=True)
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    # Chave fixa das categorias que o sistema usa nos lançamentos automáticos
    # ("sales", "card_fees"...). O usuário pode renomear; a chave não muda.
    system_key = models.SlugField(max_length=40, blank=True)
    parent = models.ForeignKey("self", null=True, blank=True, related_name="children", on_delete=models.PROTECT)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code", "name"]
        verbose_name_plural = "financial categories"
        constraints = [
            models.UniqueConstraint(fields=["account", "kind", "name"], condition=alive(), name="uniq_fin_category"),
            models.UniqueConstraint(fields=["account", "system_key"], condition=alive() & ~models.Q(system_key=""),
                                    name="uniq_fin_category_system_key"),
        ]

    def __str__(self):
        return f"{self.code} {self.name}".strip()

    def code_base(self):
        return code_from(self.name, "categoria")


class Frequency(models.TextChoices):
    """De quanto em quanto vencem as parcelas (e as recorrências)."""
    MONTHLY = "monthly", "Todo mês"
    WEEKLY = "weekly", "Toda semana"
    DAILY = "daily", "Todo dia"


class Weekday(models.IntegerChoices):
    MONDAY = 0, "Segunda"
    TUESDAY = 1, "Terça"
    WEDNESDAY = 2, "Quarta"
    THURSDAY = 3, "Quinta"
    FRIDAY = 4, "Sexta"
    SATURDAY = 5, "Sábado"
    SUNDAY = 6, "Domingo"


class ScheduleMixin(models.Model):
    """Como vencem as parcelas: frequência + dia do mês (mensal) ou da semana (semanal) + horário,
    e os encargos de atraso (multa uma vez, juros ao mês proporcionais aos dias)."""

    frequency = models.CharField(max_length=8, choices=Frequency.choices, default=Frequency.MONTHLY)
    due_day = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Mensal: dia do vencimento (31 = último dia).")
    due_weekday = models.PositiveSmallIntegerField(choices=Weekday.choices, null=True, blank=True,
                                                   help_text="Semanal: dia da semana do vencimento.")
    due_time = models.TimeField(null=True, blank=True, help_text="Horário do vencimento (opcional).")
    fine_percent = PercentField(help_text="Multa por atraso (% sobre a parcela, uma vez).")
    interest_percent = PercentField(help_text="Juros por atraso (% ao mês, proporcional aos dias).")

    class Meta:
        abstract = True


class TitleStatus(models.TextChoices):
    OPEN = "open", "Em aberto"
    PARTIAL = "partial", "Pago parcialmente"
    PAID = "paid", "Pago"
    CANCELLED = "cancelled", "Cancelado"


class FinancialTitle(ScheduleMixin, StoreModel):
    class Kind(models.TextChoices):
        RECEIVABLE = "receivable", "A receber"
        PAYABLE = "payable", "A pagar"

    kind = models.CharField(max_length=10, choices=Kind.choices, db_index=True)
    description = models.CharField(max_length=255)
    customer = models.ForeignKey(
        "starrp.Customer", null=True, blank=True, related_name="titles", on_delete=models.PROTECT
    )
    supplier = models.ForeignKey(
        "starrp.Supplier", null=True, blank=True, related_name="titles", on_delete=models.PROTECT
    )
    category = models.ForeignKey(
        FinancialCategory, null=True, blank=True, related_name="titles", on_delete=models.SET_NULL
    )
    document_number = models.CharField(max_length=60, blank=True)
    issue_date = models.DateField()
    total = MoneyField()
    status = models.CharField(max_length=10, choices=TitleStatus.choices, default=TitleStatus.OPEN, db_index=True)
    # Origem automática (crediário, cartão a receber, duplicata de NF-e).
    sale = models.ForeignKey("starrp.Sale", null=True, blank=True, related_name="titles", on_delete=models.PROTECT)
    payment = models.ForeignKey("starrp.Payment", null=True, blank=True, related_name="titles", on_delete=models.PROTECT)
    inbound_nfe = models.ForeignKey(
        "starrp.InboundNFe", null=True, blank=True, related_name="titles", on_delete=models.PROTECT
    )
    notes = models.TextField(blank=True)
    # Gerado por uma recorrência: o vencimento que ele cobre. Uma recorrência, um título por vencimento.
    recurring = models.ForeignKey("starrp.RecurringTitle", null=True, blank=True, related_name="titles",
                                  on_delete=models.SET_NULL)
    recurring_period = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-issue_date"]
        constraints = [
            models.CheckConstraint(
                condition=~(models.Q(customer__isnull=False) & models.Q(supplier__isnull=False)),
                name="title_single_counterparty",
            ),
            models.UniqueConstraint(fields=["recurring", "recurring_period"],
                                    condition=alive() & models.Q(recurring__isnull=False), name="uniq_title_recurring_period"),
        ]

    def __str__(self):
        return self.description


class Installment(TenantModel):
    store_lookup = "title__store"

    title = models.ForeignKey(FinancialTitle, related_name="installments", on_delete=models.CASCADE)
    number = models.PositiveSmallIntegerField(default=1)
    due_date = models.DateField(db_index=True)
    amount = MoneyField()
    interest = MoneyField()
    fine = MoneyField()
    discount = MoneyField()
    # Parte do `discount` combinada no lançamento (editando a parcela), não numa baixa: desfazer a baixa volta a ela,
    # e a DRE a conta na competência do título.
    planned_discount = MoneyField()
    paid_amount = MoneyField()
    # Parte do pago que veio do crédito do cliente/fornecedor (sem dinheiro novo na conta).
    credit_used = MoneyField()
    paid_at = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=TitleStatus.choices, default=TitleStatus.OPEN, db_index=True)

    class Meta:
        ordering = ["due_date", "number"]
        constraints = [
            models.UniqueConstraint(fields=["title", "number"], condition=alive(), name="uniq_installment_number"),
        ]

    @property
    def balance(self):
        return self.amount + self.interest + self.fine - self.discount - self.paid_amount


class InstallmentSettlement(TenantModel):
    """Cada baixa da parcela (e o desfazer dela, com valores negativos), na data em que aconteceu: a DRE de um mês
    não muda quando a parcela recebe outra baixa no mês seguinte."""

    store_lookup = "installment__title__store"

    installment = models.ForeignKey(Installment, related_name="settlements", on_delete=models.CASCADE)
    date = models.DateField(db_index=True)
    amount = MoneyField()
    interest = MoneyField()
    fine = MoneyField()
    discount = MoneyField()
    credit = MoneyField()

    class Meta:
        ordering = ["date", "created_at"]


class FinancialTransaction(TenantModel):
    store_lookup = "financial_account__store"
    store_shared_when_null = True

    class Kind(models.TextChoices):
        IN = "in", "Entrada"
        OUT = "out", "Saída"

    financial_account = models.ForeignKey(FinancialAccount, related_name="transactions", on_delete=models.PROTECT)
    kind = models.CharField(max_length=3, choices=Kind.choices)
    amount = MoneyField()
    date = models.DateField(db_index=True)
    description = models.CharField(max_length=255)
    category = models.ForeignKey(
        FinancialCategory, null=True, blank=True, related_name="transactions", on_delete=models.SET_NULL
    )
    installment = models.ForeignKey(
        Installment, null=True, blank=True, related_name="transactions", on_delete=models.PROTECT
    )
    # Avulso com cliente/fornecedor: pagamento extra ou adiantamento — vira crédito da parte.
    customer = models.ForeignKey("starrp.Customer", null=True, blank=True, related_name="financial_transactions",
                                 on_delete=models.PROTECT)
    supplier = models.ForeignKey("starrp.Supplier", null=True, blank=True, related_name="financial_transactions",
                                 on_delete=models.PROTECT)
    # Transferência entre contas = duas transações com o mesmo par.
    transfer_pair = models.UUIDField(null=True, blank=True, db_index=True)
    # Origem dos lançamentos automáticos (caixa, venda, pagamento).
    cash_session = models.ForeignKey("starrp.CashSession", null=True, blank=True, related_name="financial_transactions",
                                     on_delete=models.PROTECT)
    sale = models.ForeignKey("starrp.Sale", null=True, blank=True, related_name="financial_transactions",
                             on_delete=models.PROTECT)
    payment = models.ForeignKey("starrp.Payment", null=True, blank=True, related_name="financial_transactions",
                                on_delete=models.PROTECT)
    reversal_of = models.ForeignKey("self", null=True, blank=True, related_name="reversals", on_delete=models.PROTECT)
    # Identidade da origem: o mesmo evento nunca lança duas vezes (reenvio, retry).
    source_key = models.CharField(max_length=200, blank=True)
    reconciled = models.BooleanField(default=False)
    operator = user_fk("+")

    class Meta:
        ordering = ["-date", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["account", "source_key"], condition=alive() & ~models.Q(source_key=""),
                                    name="uniq_fin_transaction_source_key"),
        ]


class RecurringTitle(ScheduleMixin, StoreModel):
    """Conta que se repete (mensalidade de cliente, aluguel, assinatura, diária): gera um título por
    vencimento — todo mês no `due_day`, toda semana no `due_weekday` ou todo dia —, `lead_days` antes."""

    kind = models.CharField(max_length=10, choices=FinancialTitle.Kind.choices, db_index=True)
    description = models.CharField(max_length=255)
    customer = models.ForeignKey("starrp.Customer", null=True, blank=True, related_name="recurring_titles",
                                 on_delete=models.PROTECT)
    supplier = models.ForeignKey("starrp.Supplier", null=True, blank=True, related_name="recurring_titles",
                                 on_delete=models.PROTECT)
    category = models.ForeignKey(FinancialCategory, null=True, blank=True, related_name="recurring_titles",
                                 on_delete=models.SET_NULL)
    amount = MoneyField()
    start_date = models.DateField(help_text="Primeiro mês que gera.")
    end_date = models.DateField(null=True, blank=True, help_text="Vazio = sem fim.")
    lead_days = models.PositiveSmallIntegerField(default=10, help_text="Quantos dias antes do vencimento o título nasce.")
    next_period = models.DateField(null=True, blank=True, help_text="Próximo vencimento a gerar.")
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["description"]
        constraints = [
            models.CheckConstraint(
                condition=~(models.Q(customer__isnull=False) & models.Q(supplier__isnull=False)),
                name="recurring_single_counterparty",
            ),
        ]

    def __str__(self):
        return self.description
