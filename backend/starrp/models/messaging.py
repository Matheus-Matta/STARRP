"""Mensagens ao cliente pelas integrações de comunicação (e-mail SMTP da conta, WhatsApp pelo StarChats).

`OutboundMessage` é o registro de cada envio (a cobrança mandada, o lembrete de vencimento, o aviso de atraso): mostra
na linha do tempo do título o que saiu, por onde e se deu certo, e a `key` única impede mandar o mesmo aviso duas vezes
(a tarefa diária que roda de novo, dois workers ao mesmo tempo). Envio manual ("Enviar ao cliente") vai sem chave.

`IntegrationContact` guarda o contato e a conversa do cliente no StarChats: a 1ª mensagem cria, as próximas reusam.
"""
from django.db import models

from starrp.models.base import StoreModel, TenantModel, alive, user_fk


class OutboundMessage(StoreModel):
    class Channel(models.TextChoices):
        EMAIL = "email", "E-mail"
        WHATSAPP = "whatsapp", "WhatsApp"

    class Status(models.TextChoices):
        PENDING = "pending", "Enviando"
        SENT = "sent", "Enviada"
        FAILED = "failed", "Falhou"
        SKIPPED = "skipped", "Não enviada"

    # Vazio: saiu pelo e-mail do sistema (a conta sem a integração E-mail (SMTP) ativa).
    integration = models.ForeignKey("starrp.Integration", null=True, blank=True, related_name="+",
                                    on_delete=models.PROTECT)
    channel = models.CharField(max_length=10, choices=Channel.choices)
    purpose = models.CharField(max_length=40, help_text="A ação da integração (send_charge, due_reminder...).")
    customer = models.ForeignKey("starrp.Customer", null=True, blank=True, related_name="+", on_delete=models.SET_NULL)
    installment = models.ForeignKey("starrp.Installment", null=True, blank=True, related_name="messages",
                                    on_delete=models.SET_NULL)
    charge = models.ForeignKey("starrp.InstallmentCharge", null=True, blank=True, related_name="+",
                               on_delete=models.SET_NULL)
    sale = models.ForeignKey("starrp.Sale", null=True, blank=True, related_name="+", on_delete=models.SET_NULL)
    to = models.CharField(max_length=254, blank=True, help_text="E-mail ou telefone do envio.")
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField(blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, db_index=True)
    error = models.CharField(max_length=500, blank=True)
    external_id = models.CharField(max_length=120, blank=True)
    key = models.CharField(max_length=160, blank=True, help_text="Vazio = envio manual (pode repetir).")
    sent_by = user_fk("+")

    store_lookup = "store"

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["integration", "key"], condition=alive() & ~models.Q(key=""),
                                    name="uniq_outbound_message_key"),
            models.UniqueConstraint(fields=["account", "key"],
                                    condition=alive(integration__isnull=True) & ~models.Q(key=""),
                                    name="uniq_outbound_system_key"),
        ]
        indexes = [models.Index(fields=["account", "installment", "created_at"], name="outmsg_inst_idx")]

    def __str__(self):
        return f"{self.get_channel_display()} {self.purpose} → {self.to}"


class IntegrationContact(TenantModel):
    """O cliente no serviço de mensagens (contato, origem na caixa e conversa no StarChats)."""

    store_lookup = None

    integration = models.ForeignKey("starrp.Integration", related_name="+", on_delete=models.CASCADE)
    customer = models.ForeignKey("starrp.Customer", related_name="+", on_delete=models.CASCADE)
    phone = models.CharField(max_length=20, help_text="O número usado: mudou o telefone do cliente, recria.")
    contact_id = models.CharField(max_length=60, blank=True)
    source_id = models.CharField(max_length=120, blank=True)
    conversation_id = models.CharField(max_length=60, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["integration", "customer"], condition=alive(),
                                    name="uniq_integration_contact"),
        ]
