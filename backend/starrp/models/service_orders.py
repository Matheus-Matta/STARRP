"""Ordens de serviço: qualquer serviço em que o cliente deixa algo com a loja (assistência técnica, oficina, costura,
relojoaria, manutenção) — entrada, bancada e saída.

1. ENTRADA: o cliente traz o objeto. Fica registrado o que é (`item`, marca, modelo, nº de série), o defeito que o cliente
   relatou, os acessórios que vieram, o estado em que chegou e quem recebeu. Sai o comprovante de entrada.
2. BANCADA: o técnico (o responsável, `assignee`) registra tudo no histórico (`ServiceOrderEntry`: diagnóstico, testes,
   peças, observações) — fica arquivado e entra na busca da lista, para pesquisas futuras. Fotos e laudos vão na aba
   Documentos (a mesma de todo cadastro).
3. ORÇAMENTO: diz se tem conserto e quanto é, com itens do catálogo (peças e mão de obra). A aprovação vem pelo
   ORÇAMENTO do sistema (link com senha; o aceite já gera a conta a receber) ou no balcão/telefone.
4. SAÍDA: pronto → o cliente retira (entrega registrada, peças saem do estoque, conta a receber se ainda não foi gerada).
   Sem conserto ou orçamento recusado → aguarda o dono buscar até o prazo; passado o prazo, pode ser descartado,
   sempre com a autorização (usuário e senha) de quem tem `service_orders.discard`.
Regras em `services/service_orders.py`.
"""
from django.db import models

from starrp.models.base import MoneyField, StoreModel, TenantModel, user_fk
from starrp.models.fields import QuantityField


class ServiceOrder(StoreModel):
    class Status(models.TextChoices):
        RECEIVED = "received", "Entrada"
        BENCH = "bench", "Em bancada"
        WAITING = "waiting", "Aguardando aprovação"
        APPROVED = "approved", "Em execução"
        READY = "ready", "Pronto para retirada"
        PICKUP = "pickup", "Aguardando retirada"
        DELIVERED = "delivered", "Entregue"
        DISCARDED = "discarded", "Descartado"
        CANCELLED = "cancelled", "Cancelado"

    class Outcome(models.TextChoices):
        REPAIRED = "repaired", "Serviço feito"
        NO_REPAIR = "no_repair", "Sem conserto"
        DECLINED = "declined", "Orçamento recusado"

    number = models.PositiveIntegerField(null=True, blank=True, db_index=True)
    customer = models.ForeignKey("starrp.Customer", related_name="service_orders", on_delete=models.PROTECT)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RECEIVED, db_index=True)
    outcome = models.CharField(max_length=10, choices=Outcome.choices, blank=True)
    # ── Entrada ──
    item = models.CharField("Equipamento / objeto", max_length=160)
    brand = models.CharField(max_length=80, blank=True)
    model_name = models.CharField("Modelo", max_length=120, blank=True)
    serial = models.CharField("Nº de série / identificação", max_length=120, blank=True, db_index=True)
    reported_problem = models.TextField("Defeito relatado")
    accessories = models.JSONField(default=list, blank=True, help_text="O que veio junto (carregador, cabo, capa...).")
    condition = models.TextField("Estado na entrada", blank=True, help_text="Riscos, marcas, peças faltando.")
    received_by = user_fk("+", verbose_name="Recebido por")
    assignee = user_fk("+", verbose_name="Técnico responsável")
    expected_at = models.DateField("Previsão", null=True, blank=True)
    # ── Diagnóstico e orçamento ──
    diagnosis = models.TextField("Diagnóstico", blank=True)
    proposal = models.ForeignKey("starrp.Proposal", null=True, blank=True, related_name="service_orders",
                                 on_delete=models.SET_NULL)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_name = models.CharField("Aprovado por (cliente)", max_length=120, blank=True)
    approved_channel = models.CharField(max_length=40, blank=True, help_text="Link, balcão, telefone, WhatsApp.")
    # ── Saída ──
    finished_at = models.DateTimeField(null=True, blank=True, help_text="Serviço pronto ou encerrado sem conserto.")
    pickup_days = models.PositiveSmallIntegerField(
        "Prazo para retirada (dias)", default=90, help_text="Depois disso, sem retirada, pode ser descartado (com autorização).")
    pickup_deadline = models.DateField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    delivered_by = user_fk("+")
    delivered_to = models.CharField("Retirado por", max_length=120, blank=True)
    delivered_document = models.CharField(max_length=20, blank=True)
    billed_at = models.DateTimeField(null=True, blank=True)
    discarded_at = models.DateTimeField(null=True, blank=True)
    discard_authorized_by = user_fk("+")
    discard_reason = models.CharField(max_length=500, blank=True)
    # ── Aberta pela venda (produto com "abre ordem de serviço na venda") ──
    sale = models.ForeignKey("starrp.Sale", null=True, blank=True, related_name="service_orders", on_delete=models.PROTECT)
    sale_item = models.ForeignKey("starrp.SaleItem", null=True, blank=True, related_name="service_orders",
                                  on_delete=models.PROTECT)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["account", "status", "created_at"])]

    def __str__(self):
        return f"OS {self.number or ''} - {self.item}".replace("  ", " ")


class ServiceOrderItem(TenantModel):
    """Peça ou mão de obra do orçamento da OS (produto ou serviço do catálogo, com o preço combinado)."""

    store_lookup = "order__store"

    order = models.ForeignKey(ServiceOrder, related_name="items", on_delete=models.CASCADE)
    variant = models.ForeignKey("starrp.ProductVariant", related_name="+", on_delete=models.PROTECT)
    description = models.CharField(max_length=180, blank=True, help_text="Vazio = o nome do produto/serviço.")
    quantity = QuantityField(default=1)
    unit_price = MoneyField()
    position = models.PositiveSmallIntegerField(default=1)
    # O item que veio da venda: já foi pago e já saiu do estoque nela (a OS não cobra nem baixa de novo).
    sale_item = models.ForeignKey("starrp.SaleItem", null=True, blank=True, related_name="+", on_delete=models.PROTECT)

    class Meta:
        ordering = ["position", "created_at"]

    def __str__(self):
        return self.description or str(self.variant_id)


class ServiceOrderEntry(TenantModel):
    """Uma linha do histórico de bancada. Não se edita nem se apaga: é o registro do que foi feito."""

    class Kind(models.TextChoices):
        NOTE = "note", "Observação"
        DIAGNOSIS = "diagnosis", "Diagnóstico"
        TEST = "test", "Teste"
        PART = "part", "Peça"
        CONTACT = "contact", "Contato com o cliente"
        STATUS = "status", "Andamento"

    store_lookup = "order__store"

    order = models.ForeignKey(ServiceOrder, related_name="entries", on_delete=models.CASCADE)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.NOTE)
    text = models.TextField()

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return self.text[:60]
