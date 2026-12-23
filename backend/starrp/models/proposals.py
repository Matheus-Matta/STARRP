"""Orçamentos (propostas) com planos para o cliente escolher.

Um orçamento é para UM cliente e tem uma ou mais OPÇÕES (planos): "PDV + equipamentos", "Só o PDV",
"Só os equipamentos". Cada opção tem ITENS, do catálogo (produto ou serviço) ou LIVRES (só descrição e valor:
"+1 mês de suporte", "Módulo fiscal"), cobrados uma vez (equipamento, implantação) ou todo mês (mensalidade). Um item
pode ser OPCIONAL: o cliente marca no checkbox se quer levar; e pode deixar o cliente mudar a QUANTIDADE (até um
máximo). Os itens se agrupam em SEÇÕES ("Adicionais", "Suporte"...): vazio = os itens principais da opção.

O cliente abre por um link com senha (`token` + `password_hash`, sem login), escolhe a opção, personaliza e
aceita. O aceite grava uma FOTO do que foi escolhido (`accepted_snapshot`, com os preços conferidos no servidor):
mudar o orçamento depois não muda o que o cliente aceitou. Aceito, ele não se edita mais; "Gerar cobranças"
cria o título a receber (o que é cobrado uma vez, em parcelas) e a recorrência (o mensal).
"""
from django.db import models

from starrp.core.secrets import EncryptedTextField
from starrp.models.base import MoneyField, StoreModel, TenantModel, user_fk
from starrp.models.fields import QuantityField


class Proposal(StoreModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Rascunho"
        SENT = "sent", "Enviado"
        VIEWED = "viewed", "Visto pelo cliente"
        ACCEPTED = "accepted", "Aceito"
        DECLINED = "declined", "Recusado"
        CANCELLED = "cancelled", "Cancelado"

    number = models.PositiveIntegerField(null=True, blank=True, db_index=True)
    title = models.CharField(max_length=160)
    customer = models.ForeignKey("starrp.Customer", related_name="proposals", on_delete=models.PROTECT)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True)
    valid_until = models.DateField(null=True, blank=True, help_text="Depois desta data o cliente não aceita mais.")
    intro = models.TextField(blank=True, help_text="Mensagem que o cliente lê no topo do orçamento.")
    terms = models.TextField(blank=True, help_text="Condições: prazo de entrega, garantia, forma de pagamento.")
    # Aceito → o financeiro nasce sozinho (services/proposals.bill): "uma vez" vira conta a receber nestas parcelas e o
    # mensal vira conta recorrente. Sem boleto: quem quiser gera depois, na conta.
    installments = models.PositiveSmallIntegerField(
        default=1, help_text="Em quantas parcelas o que é cobrado uma vez (1 = à vista).")
    first_due_days = models.PositiveSmallIntegerField(
        default=0, help_text="Dias depois do aceite para o 1º vencimento (0 = no dia do aceite). Vale para a mensalidade.")
    seller = user_fk("+", verbose_name="Vendedor")
    # Afiliado que trouxe o orçamento (o que ele mesmo cria já vem com ele): ganha sobre o que for recebido.
    affiliate = models.ForeignKey("starrp.Affiliate", null=True, blank=True, related_name="proposals",
                                  on_delete=models.SET_NULL)

    # Link do cliente: o token vai na URL; a senha vai separada. Confere-se pelo hash; a cópia CIFRADA serve só para
    # a equipe ver de novo o que mandou (fora do histórico e da auditoria, como todo campo cifrado).
    token = models.CharField(max_length=80, null=True, blank=True, unique=True)
    password_hash = models.CharField(max_length=128, blank=True)
    password_secret = EncryptedTextField(blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    viewed_at = models.DateTimeField(null=True, blank=True)

    # Resposta do cliente.
    accepted_option = models.ForeignKey("starrp.ProposalOption", null=True, blank=True, related_name="+",
                                        on_delete=models.SET_NULL)
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_name = models.CharField(max_length=120, blank=True, help_text="Nome de quem aceitou.")
    accepted_document = models.CharField(max_length=20, blank=True, help_text="CPF/CNPJ de quem aceitou.")
    accepted_ip = models.GenericIPAddressField(null=True, blank=True)
    accepted_snapshot = models.JSONField(default=dict, blank=True)
    declined_at = models.DateTimeField(null=True, blank=True)
    decline_reason = models.CharField(max_length=500, blank=True)

    billed_at = models.DateTimeField(null=True, blank=True)
    billed_by = user_fk("+")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["account", "status", "created_at"])]

    def __str__(self):
        return f"Orçamento {self.number or ''} - {self.title}".replace("  ", " ")


class ProposalOption(TenantModel):
    """Um plano do orçamento ("PDV + equipamentos"). A ordem é a da tela do cliente."""

    store_lookup = "proposal__store"

    proposal = models.ForeignKey(Proposal, related_name="options", on_delete=models.CASCADE)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    is_recommended = models.BooleanField(default=False, help_text="Aparece em destaque para o cliente.")
    position = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["position", "created_at"]

    def __str__(self):
        return self.name


class ProposalItem(TenantModel):
    class Billing(models.TextChoices):
        ONCE = "once", "Uma vez"
        MONTHLY = "monthly", "Mensal"

    store_lookup = "option__proposal__store"

    option = models.ForeignKey(ProposalOption, related_name="items", on_delete=models.CASCADE)
    # Vazio = item livre (sem catálogo): o nome é a descrição e o preço é o digitado.
    variant = models.ForeignKey("starrp.ProductVariant", null=True, blank=True, related_name="+", on_delete=models.PROTECT)
    section = models.CharField(max_length=80, blank=True, help_text="Grupo do item (\"Adicionais\"). Vazio = principais.")
    description = models.CharField(max_length=180, blank=True, help_text="Vazio = o nome do produto/serviço.")
    details = models.CharField(max_length=500, blank=True, help_text="Detalhe para o cliente (o que inclui).")
    quantity = QuantityField(default=1)
    unit_price = MoneyField()
    billing = models.CharField(max_length=8, choices=Billing.choices, default=Billing.ONCE)
    optional = models.BooleanField(default=False, help_text="O cliente escolhe se leva (checkbox).")
    selected = models.BooleanField(default=True, help_text="Opcional: já vem marcado.")
    quantity_editable = models.BooleanField(default=False, help_text="O cliente pode mudar a quantidade.")
    max_quantity = QuantityField(null=True, blank=True, default=None)
    position = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["position", "created_at"]

    def __str__(self):
        return self.description or str(self.variant_id or "")
