"""Stripe (cobranças: boleto e cartão). Docs: https://docs.stripe.com/api

Cada parcela a receber vira uma FATURA do Stripe (`collection_method=send_invoice`): o cliente abre a página da
fatura e paga por boleto ou cartão. O aviso `invoice.paid` do webhook marca a cobrança paga e, com a baixa
automática ligada, baixa a parcela na conta financeira escolhida. Teste x produção vem da própria chave
(`sk_test_...` x `sk_live_...`).

Chamadas diretas na API REST (sem o SDK): formulário `application/x-www-form-urlencoded` e chave de idempotência,
para um clique repetido não criar duas faturas.
"""
import hashlib
import hmac
import time
from datetime import datetime, time as dtime
from decimal import Decimal

import requests
from django.utils import timezone

from starrp.core.errors import BusinessError

from .base import CheckResult, Field, IntegrationType, Purpose, register
from .rules import TITLE, title_context

API = "https://api.stripe.com/v1"
#: Entrega com carimbo mais velho que isso é recusada (reenvio capturado de terceiros).
TOLERANCE_SECONDS = 300
METHODS = {"boleto_card": ["boleto", "card"], "boleto": ["boleto"], "card": ["card"]}


def _cents(value):
    return int((Decimal(value) * 100).quantize(Decimal("1")))


@register
class Stripe(IntegrationType):
    key = "stripe"
    label = "Stripe"
    description = "Faturas com boleto e cartão para as contas a receber, com baixa automática pelo webhook."
    category = "Cobrança"
    icon = "pi pi-credit-card"
    docs_url = "https://docs.stripe.com/invoicing"
    supports_webhooks = True
    webhook_secret_field = "webhook_secret"
    charges = True
    fields = (
        Field("secret_key", "Chave secreta", "secret", required=True, placeholder="sk_test_... ou sk_live_...",
              help="No Stripe: Desenvolvedores → Chaves de API. sk_test_ cria faturas de teste; sk_live_, reais. "
                   "Pode ser uma chave restrita com acesso a Clientes, Faturas e Itens de fatura."),
        Field("financial_account", "Conta financeira do Stripe", "relation", relation="/finance/accounts/",
              help="Onde entram os valores recebidos (o saldo que fica no Stripe). Precisa dela para a baixa automática."),
        Field("webhook_secret", "Segredo do webhook", "secret", placeholder="whsec_...",
              help="No Stripe: Desenvolvedores → Webhooks → adicione o endereço desta integração com os eventos "
                   "invoice.paid, invoice.voided e invoice.marked_uncollectible, e cole aqui o segredo de assinatura."),
        Field("payment_methods", "Formas de pagamento", "select", default="boleto_card",
              options=(("boleto_card", "Boleto e cartão"), ("boleto", "Só boleto"), ("card", "Só cartão")),
              help="As formas precisam estar ativas na sua conta do Stripe (Configurações → Formas de pagamento)."),
    )
    purposes = (
        Purpose("receivable_boleto", "Gerar cobrança das contas a receber",
                "Botão \"Gerar cobrança\" em cada parcela a receber: cria a fatura com o link de pagamento.",
                default=True, rules=TITLE),
        Purpose("auto_settle", "Dar baixa automática ao receber",
                "O aviso de pagamento do Stripe baixa a parcela na conta financeira do Stripe.", default=True, rules=TITLE),
        Purpose("notify_customer", "O Stripe envia a fatura ao cliente",
                "E-mail do Stripe com o link da fatura (o cliente precisa ter e-mail no cadastro).", rules=TITLE),
    )

    # --- API -----------------------------------------------------------------------------------------
    @property
    def live(self):
        return str(self.get("secret_key", "")).startswith(("sk_live_", "rk_live_"))

    def request(self, method, path, data=None, idempotency_key=None):
        headers = {"User-Agent": "Starrp"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return requests.request(method, f"{API}{path}", auth=(self.get("secret_key", ""), ""), data=data,
                                headers=headers, timeout=20)

    def call(self, method, path, data=None, idempotency_key=None):
        """Chamada que precisa dar certo: erro do Stripe vira `BusinessError` com a mensagem dele."""
        try:
            response = self.request(method, path, data, idempotency_key)
        except requests.RequestException:
            raise BusinessError("O Stripe não respondeu. Tente de novo em instantes.", code="stripe_unavailable") from None
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not response.ok:
            message = (body.get("error") or {}).get("message") or f"O Stripe respondeu {response.status_code}."
            raise BusinessError(f"Stripe: {message}", code="stripe_error")
        return body

    def test(self):
        if not self.get("secret_key"):
            return CheckResult(False, "Informe a chave secreta.")
        try:
            response = self.request("GET", "/account")
        except requests.RequestException:
            return CheckResult(False, "O Stripe não respondeu. Tente de novo em instantes.")
        if response.status_code == 401:
            return CheckResult(False, "Chave recusada pelo Stripe.")
        if not response.ok:
            return CheckResult(False, f"O Stripe respondeu {response.status_code}.")
        try:
            body = response.json()
        except ValueError:
            body = {}
        name = ((body.get("settings") or {}).get("dashboard") or {}).get("display_name") or body.get("email") or ""
        where = "produção" if self.live else "teste"
        return CheckResult(True, f"Conectado ao Stripe ({where}){': ' + name if name else ''}.", {"account_name": name})

    # --- cobrança ------------------------------------------------------------------------------------
    def create_charge(self, charge, customer):
        part = charge.installment
        title = part.title
        customer_ref = charge.customer_ref
        if not customer_ref:
            data = {"name": customer.name[:256], "metadata[starrp_customer]": str(customer.pk)}
            if customer.email:
                data["email"] = customer.email
            customer_ref = self.call("POST", "/customers", data, f"starrp-cus-{customer.pk}-{self.integration.pk}")["id"]

        # Vencimento ao fim do dia (horário de Brasília vira UTC no Stripe); a fatura não aceita vencimento passado.
        due = datetime.combine(charge.due_date, dtime(23, 59), tzinfo=timezone.get_current_timezone())
        data = {"customer": customer_ref, "collection_method": "send_invoice", "currency": "brl",
                "due_date": int(due.timestamp()), "auto_advance": "false", "pending_invoice_items_behavior": "exclude",
                "description": f"{title.description} — parcela {part.number}"[:500],
                "metadata[starrp_charge]": str(charge.pk), "metadata[starrp_installment]": str(part.pk)}
        for i, method in enumerate(METHODS.get(self.get("payment_methods"), METHODS["boleto_card"])):
            data[f"payment_settings[payment_method_types][{i}]"] = method
        key = f"starrp-charge-{charge.pk}"
        invoice = self.call("POST", "/invoices", data, f"{key}-invoice")
        self.call("POST", "/invoiceitems", {
            "customer": customer_ref, "invoice": invoice["id"], "currency": "brl", "amount": _cents(charge.amount),
            "description": f"{title.description} — parcela {part.number}"[:500],
        }, f"{key}-item")
        invoice = self.call("POST", f"/invoices/{invoice['id']}/finalize", {"auto_advance": "false"}, f"{key}-finalize")
        if self.allows("notify_customer", title_context(title, charge.amount)) and customer.email:
            self.call("POST", f"/invoices/{invoice['id']}/send", None, f"{key}-send")
        return {"external_id": invoice["id"], "url": invoice.get("hosted_invoice_url") or "",
                "pdf_url": invoice.get("invoice_pdf") or "", "customer_ref": customer_ref}

    def cancel_charge(self, charge):
        self.call("POST", f"/invoices/{charge.external_id}/void", None, f"starrp-void-{charge.pk}")

    def charge_event(self, payload):
        kind = payload.get("type")
        invoice = (payload.get("data") or {}).get("object") or {}
        if invoice.get("object") != "invoice" or not invoice.get("id"):
            return None
        if kind == "invoice.paid":
            paid_at = (invoice.get("status_transitions") or {}).get("paid_at") or payload.get("created") or time.time()
            day = timezone.localdate(datetime.fromtimestamp(int(paid_at), tz=timezone.get_current_timezone()))
            return {"external_id": invoice["id"], "status": "paid",
                    "amount": (Decimal(int(invoice.get("amount_paid") or 0)) / 100).quantize(Decimal("0.01")),
                    "date": day}
        if kind in ("invoice.voided", "invoice.marked_uncollectible"):
            return {"external_id": invoice["id"], "status": "cancelled"}
        return None

    # --- webhook -------------------------------------------------------------------------------------
    def verify_webhook(self, raw_body, headers, payload):
        """Assinatura do Stripe: `Stripe-Signature: t=<unix>,v1=<hmac>` com HMAC-SHA256 de "<t>.<corpo>"."""
        secret = str(self.get("webhook_secret") or "")
        header = str(headers.get("stripe-signature") or "")
        parts = [item.split("=", 1) for item in header.split(",") if "=" in item]
        stamp = next((v for k, v in parts if k.strip() == "t"), "")
        signatures = [v.strip() for k, v in parts if k.strip() == "v1"]
        if not (secret and stamp.isdigit() and signatures):
            return False
        if abs(time.time() - int(stamp)) > TOLERANCE_SECONDS:
            return False
        expected = hmac.new(secret.encode(), f"{stamp}.".encode() + raw_body, hashlib.sha256).hexdigest()
        return any(hmac.compare_digest(expected, sig) for sig in signatures)

    def webhook_event_id(self, headers, payload, raw_body=b""):
        return str(payload.get("id") or "")

    def webhook_event_type(self, headers, payload):
        return str(payload.get("type") or "")

