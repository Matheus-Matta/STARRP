"""Asaas (cobranças: boleto, Pix, cartão). Docs: https://docs.asaas.com

- `create_charge`: cliente no Asaas (com CPF/CNPJ, reaproveitado) + a cobrança (`/payments`) da parcela, com a multa e
  os juros de atraso do título (o Asaas soma ao pagar depois do vencimento); devolve o link da fatura e o PDF do
  boleto (`bankSlipUrl`), que é anexado ao título;
- `cancel_charge`: remove a cobrança no Asaas;
- `charge_event`: o webhook (token conferido) PAYMENT_RECEIVED/PAYMENT_CONFIRMED → paga (o que passou do valor original
  é multa + juros: `late_fee`); PAYMENT_DELETED → cancelada.
O Asaas não tem chave de idempotência: a cobrança leva `externalReference` = id da cobrança aqui, e antes de criar
procura por ela (o clique repetido/reenvio não gera boleto duplicado).
"""
import hmac
from datetime import date
from decimal import Decimal

import requests

from starrp.core.errors import BusinessError

from .base import CheckResult, Field, IntegrationType, Purpose, billing_address, digits, fetch_document, register
from .rules import TITLE, title_context

ZERO = Decimal("0")


def late_terms(title):
    """Multa (% uma vez) e juros (% ao mês) do título no formato do Asaas; sem percentual, nada vai."""
    terms = {}
    if (title.fine_percent or 0) > 0:
        terms["fine"] = {"value": float(title.fine_percent), "type": "PERCENTAGE"}
    if (title.interest_percent or 0) > 0:
        terms["interest"] = {"value": float(title.interest_percent)}
    return terms


BASE_URLS = {"sandbox": "https://api-sandbox.asaas.com/v3", "production": "https://api.asaas.com/v3"}


@register
class Asaas(IntegrationType):
    key = "asaas"
    label = "Asaas"
    description = "Boletos, Pix e cartão das contas a receber e das cobranças recorrentes, com baixa automática."
    category = "Cobrança"
    icon = "pi pi-wallet"
    logo = "/integrations/asaas.png"
    docs_url = "https://docs.asaas.com"
    supports_webhooks = True
    webhook_secret_field = "webhook_token"
    charges = True
    fields = (
        Field("environment", "Ambiente", "select", required=True, default="sandbox",
              options=(("sandbox", "Sandbox (testes)"), ("production", "Produção")),
              help="Comece no sandbox: as cobranças lá não são reais."),
        Field("api_key", "Chave da API", "secret", required=True, placeholder="$aact_...",
              help="No Asaas: Integrações → Chave de API. Fica guardada e não aparece de novo."),
        Field("financial_account", "Conta financeira do Asaas", "relation", relation="/finance/accounts/",
              help="Onde entram os valores recebidos (o saldo que fica no Asaas). Vazio = escolher depois."),
        Field("webhook_token", "Token do webhook", "secret",
              help="O mesmo informado no webhook do Asaas: confirma que o aviso de pagamento veio dele."),
        Field("billing_type", "Forma padrão", "select", default="BOLETO",
              options=(("BOLETO", "Boleto (com Pix)"), ("PIX", "Pix"), ("UNDEFINED", "Cliente escolhe"))),
        Field("days_before_due", "Gerar quantos dias antes do vencimento", "number", default="10",
              help="A cobrança é criada no Asaas esta quantidade de dias antes do vencimento da parcela."),
    )
    purposes = (
        Purpose("receivable_boleto", "Gerar cobrança das contas a receber",
                "Cada parcela marcada vira um boleto/Pix no Asaas — inclusive as das contas recorrentes, que já "
                "geram o título a receber.", default=True, rules=TITLE),
        Purpose("auto_settle", "Dar baixa automática ao receber",
                "O aviso de pagamento do Asaas baixa a parcela na conta financeira do Asaas.", default=True, rules=TITLE),
        Purpose("notify_customer", "O Asaas avisa o cliente",
                "E-mail/SMS do Asaas com o boleto e os lembretes de vencimento.", rules=TITLE),
    )

    @property
    def base_url(self):
        return BASE_URLS.get(self.get("environment"), BASE_URLS["sandbox"])

    def request(self, method, path, **kwargs):
        headers = {"access_token": self.get("api_key", ""), "User-Agent": "Starrp", "Content-Type": "application/json"}
        return requests.request(method, f"{self.base_url}{path}", headers=headers, timeout=20, **kwargs)

    def test(self):
        if not self.get("api_key"):
            return CheckResult(False, "Informe a chave da API.")
        try:
            response = self.request("GET", "/myAccount/commercialInfo")
        except requests.RequestException:
            return CheckResult(False, "O Asaas não respondeu. Tente de novo em instantes.")
        if response.status_code == 401:
            return CheckResult(False, "Chave da API recusada pelo Asaas (confira o ambiente: sandbox × produção).")
        if not response.ok:
            return CheckResult(False, f"O Asaas respondeu {response.status_code}.")
        try:
            body = response.json()
        except ValueError:
            body = {}
        name = body.get("companyName") or body.get("name") or ""
        where = "sandbox" if self.get("environment") == "sandbox" else "produção"
        return CheckResult(True, f"Conectado ao Asaas ({where}){': ' + name if name else ''}.",
                           {"account_name": name})

    def verify_webhook(self, raw_body, headers, payload):
        expected = str(self.get("webhook_token") or "")
        received = str(headers.get("asaas-access-token") or "")
        return bool(expected and received) and hmac.compare_digest(expected.encode(), received.encode())

    # --- cobrança ------------------------------------------------------------------------------------
    def call(self, method, path, **kwargs):
        """Chamada que precisa dar certo: erro do Asaas vira `BusinessError` com a mensagem dele."""
        try:
            response = self.request(method, path, **kwargs)
        except requests.RequestException:
            raise BusinessError("O Asaas não respondeu. Tente de novo em instantes.", code="asaas_unavailable") from None
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if not response.ok:
            errors = [e for e in (body.get("errors") or []) if isinstance(e, dict)]
            message = "; ".join(str(e.get("description")) for e in errors if e.get("description"))
            if response.status_code == 401:
                message = message or "chave da API recusada (confira o ambiente: sandbox × produção)."
            error = BusinessError(f"Asaas: {message or f'respondeu {response.status_code}.'}", code="asaas_error")
            error.asaas_codes = {str(e.get("code") or "") for e in errors}
            raise error
        return body

    def _customer(self, customer, notify):
        document = digits(customer.document)
        if len(document) not in (11, 14):
            raise BusinessError("Asaas: informe o CPF/CNPJ do cliente para gerar o boleto.", code="charge_customer")
        found = [c for c in self.call("GET", "/customers", params={"cpfCnpj": document, "limit": 10}).get("data") or []
                 if isinstance(c, dict) and c.get("id") and not c.get("deleted")]
        if found:
            return found[0]["id"]
        data = {"name": customer.name[:200], "cpfCnpj": document, "externalReference": str(customer.pk),
                "notificationDisabled": not notify}
        if customer.email:
            data["email"] = customer.email
        address = billing_address(customer)
        if address and digits(address.zip_code):
            data.update({"postalCode": digits(address.zip_code), "address": address.street, "addressNumber": address.number,
                         "complement": address.complement, "province": address.district})
        return self.call("POST", "/customers", json=data)["id"]

    def create_charge(self, charge, customer):
        part = charge.installment
        title = part.title
        notify = self.allows("notify_customer", title_context(title, charge.amount))
        customer_ref = charge.customer_ref or self._customer(customer, notify)
        # Estável entre tentativas: a tentativa que falhou no meio (desfeita aqui) é achada lá e não duplica.
        from starrp.models import InstallmentCharge

        attempt = InstallmentCharge.all_objects.filter(installment=part).exclude(pk=charge.pk).count()
        reference = f"{part.pk}:{attempt}"
        existing = self.call("GET", "/payments", params={"externalReference": reference, "limit": 1}).get("data") or []

        body = {"billingType": self.get("billing_type") or "BOLETO",
                "value": float(charge.amount), "dueDate": charge.due_date.isoformat(),
                "description": f"{title.description} — parcela {part.number}"[:500], "externalReference": reference}
        body.update(late_terms(title))

        def post(ref):
            return self.call("POST", "/payments", json={"customer": ref, **body})

        if existing:
            payment = existing[0]
        else:
            try:
                payment = post(customer_ref)
            except BusinessError as error:
                # O cliente guardado de uma cobrança antiga não vale mais (criado no sandbox antes de passar para
                # produção, ou apagado no Asaas): acha/cria de novo pelo CPF/CNPJ e tenta uma vez.
                stale = "invalid_customer" in getattr(error, "asaas_codes", set()) or "customer" in str(error.detail).lower()
                if not (charge.customer_ref and stale):
                    raise
                customer_ref = self._customer(customer, notify)
                payment = post(customer_ref)
        if not payment.get("id"):
            raise BusinessError("Asaas: a cobrança voltou sem identificador. Tente de novo.", code="asaas_error")
        return {"external_id": payment["id"], "url": payment.get("invoiceUrl") or "",
                "pdf_url": payment.get("bankSlipUrl") or "", "customer_ref": customer_ref,
                "note": f"Nosso número {payment['nossoNumero']}" if payment.get("nossoNumero") else ""}

    def charge_document(self, charge):
        """O PDF do boleto (`bankSlipUrl`): só de *.asaas.com."""
        content = fetch_document(charge.pdf_url, ("asaas.com",), "Asaas")
        return f"boleto-parcela-{charge.installment.number}-{charge.external_id}.pdf", content

    def cancel_charge(self, charge):
        self.call("DELETE", f"/payments/{charge.external_id}")

    def charge_event(self, payload):
        event, payment = str(payload.get("event") or ""), payload.get("payment") or {}
        if not payment.get("id"):
            return None
        if event in ("PAYMENT_RECEIVED", "PAYMENT_CONFIRMED", "PAYMENT_RECEIVED_IN_CASH"):
            when = payment.get("clientPaymentDate") or payment.get("paymentDate") or payment.get("confirmedDate")
            value = Decimal(str(payment.get("value") or 0))
            # Pago depois do vencimento: `value` já vem com multa + juros e `originalValue` é o valor da cobrança.
            original = payment.get("originalValue")
            late = value - Decimal(str(original)) if original not in (None, "") else ZERO
            return {"external_id": payment["id"], "status": "paid", "amount": str(value),
                    "late_fee": str(max(late, ZERO)), "date": date.fromisoformat(when) if when else date.today()}
        if event == "PAYMENT_DELETED":
            return {"external_id": payment["id"], "status": "cancelled"}
        return None

    def webhook_event_id(self, headers, payload, raw_body=b""):
        return str(payload.get("id") or "")

    def webhook_event_type(self, headers, payload):
        return str(payload.get("event") or "")
