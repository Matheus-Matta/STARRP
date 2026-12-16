"""O que as integrações de mensagem (E-mail SMTP, StarChats) fazem, igual nos dois canais.

Os envios em si ficam em `services/customer_messages.py`: aqui só as ações (com as regras de título) e os campos de
quando mandar, que os dois tipos repetem.
"""
from .base import Field, Purpose
from .rules import TITLE

SEND_CHARGE, DUE_REMINDER, OVERDUE_NOTICE = "send_charge", "due_reminder", "overdue_notice"

PURPOSES = (
    Purpose(SEND_CHARGE, "Enviar a cobrança ao cliente",
            "Gerou o boleto/fatura da parcela (Asaas, Stripe): o cliente recebe o link para pagar.", default=True,
            rules=TITLE),
    Purpose(DUE_REMINDER, "Lembrar o vencimento",
            "Alguns dias antes do vencimento, um lembrete da parcela em aberto (com o link, se houver cobrança).",
            rules=TITLE),
    Purpose(OVERDUE_NOTICE, "Avisar o atraso",
            "Parcela vencida sem pagamento: um aviso ao cliente alguns dias depois do vencimento.", rules=TITLE),
)

WHEN_FIELDS = (
    Field("remind_days", "Lembrar quantos dias antes do vencimento", "number", default="3",
          help="Vale para \"Lembrar o vencimento\". 0 = no dia do vencimento."),
    Field("overdue_days", "Avisar quantos dias depois do vencimento", "number", default="1",
          help="Vale para \"Avisar o atraso\" (mínimo 1)."),
)
