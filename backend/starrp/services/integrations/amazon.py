"""Amazon Brasil (Selling Partner API). Docs: https://developer-docs.amazon/sp-api/docs/self-authorization

Sem login dentro do sistema: o lojista registra o PRÓPRIO app privado no Solution Provider Portal, autoriza no
console ("self-authorization") e informa aqui o client id/secret do LWA e o token de renovação (Atzr|...). O token
de renovação da Amazon não gira: o sistema só troca por um token de acesso (1 h) quando precisa.

O Brasil fica no grupo da América do Norte (host sellingpartnerapi-na) e a loja é a A2Q3Y263D00KWC.

Avisos: a Amazon não chama URL direto — entrega no EventBridge (ou SQS). O lojista liga o EventBridge a um
"API destination" apontando para o endereço do webhook, com autorização "API key": cabeçalho `X-Starrp-Token` com o
mesmo token informado aqui. O id do evento do EventBridge é a identidade da entrega.
"""
import hmac
import time

import requests

from starrp.core.errors import BusinessError

from .base import CheckResult, Field, IntegrationType, Purpose, RenewableToken, register

LWA_URL = "https://api.amazon.com/auth/o2/token"
HOSTS = {"production": "https://sellingpartnerapi-na.amazon.com",
         "sandbox": "https://sandbox.sellingpartnerapi-na.amazon.com"}
MARKETPLACE_BR = "A2Q3Y263D00KWC"
TOKEN_HEADER = "X-Starrp-Token"


@register
class Amazon(RenewableToken, IntegrationType):
    key = "amazon"
    label = "Amazon"
    description = "Marketplace (SP-API): pedidos entram como vendas, e ofertas, preços e estoque vão para a Amazon."
    category = "Marketplace"
    icon = "pi pi-amazon"
    logo = "/integrations/amazon.svg"
    docs_url = "https://developer-docs.amazon/sp-api/docs/self-authorization"
    available = False  # conexão e avisos; pedidos e estoque nas próximas fases
    supports_webhooks = True
    webhook_secret_field = "webhook_token"
    fields = (
        Field("environment", "Ambiente", "select", required=True, default="production",
              options=(("production", "Produção"), ("sandbox", "Sandbox (respostas de teste)"))),
        Field("client_id", "Client ID do LWA", "text", required=True, placeholder="amzn1.application-oa2-client....",
              help="Solution Provider Portal → o seu app → credenciais do LWA. O app é da sua conta (privado)."),
        Field("client_secret", "Client secret do LWA", "secret", required=True),
        Field("refresh_token", "Token de renovação", "secret", required=True, placeholder="Atzr|...",
              help="O app privado → Autorizar (self-authorization) → copie o token de renovação."),
        Field("selling_partner_id", "ID do vendedor (Merchant Token)", "text",
              help="Seller Central → Configurações → Informações da conta. Confere que os avisos são desta conta."),
        Field("webhook_token", "Token do webhook", "secret",
              help=f"Invente um token longo e use o MESMO no EventBridge (API destination → conexão \"API key\", "
                   f"cabeçalho {TOKEN_HEADER})."),
        Field("store", "Filial dos pedidos", "relation", relation="/stores/",
              help="Os pedidos da Amazon entram como vendas desta filial."),
    )
    purposes = (
        Purpose("import_orders", "Trazer os pedidos como vendas", default=True,
                rules=("min_amount", "max_amount", "require_customer", "require_document")),
        Purpose("sync_products", "Enviar ofertas e preços", rules=("stores", "product_categories")),
        Purpose("sync_stock", "Enviar o estoque", default=True, rules=("stores", "product_categories")),
    )
    state_fields = ("access_token", "token_expires_at", "token_renewed_at")
    state_resets = ("environment", "client_id", "client_secret", "refresh_token")

    @property
    def host(self):
        return HOSTS.get(self.get("environment"), HOSTS["production"])

    # --- token ---------------------------------------------------------------------------------------
    def renew_token(self, values):
        data = {"grant_type": "refresh_token", "refresh_token": values.get("refresh_token"),
                "client_id": values.get("client_id"), "client_secret": values.get("client_secret")}
        try:
            response = requests.post(LWA_URL, data=data, timeout=20)
        except requests.RequestException:
            raise BusinessError("Amazon: o login da Amazon (LWA) não respondeu.", code="integration_token") from None
        body = _json(response)
        if not response.ok or not body.get("access_token"):
            reason = str(body.get("error_description") or body.get("error") or response.status_code)
            raise BusinessError(f"Amazon recusou as credenciais: {reason[:160]}.", code="integration_token")
        return {"access_token": body["access_token"],
                "token_expires_at": int(time.time()) + int(body.get("expires_in") or 3600)}

    def access_token(self, force=False):
        # Sem giro: o teste antes de salvar pode trocar sem gravar (o token de renovação continua valendo).
        if self.integration is None or not self.integration.pk:
            if force or not self.token_valid(self.values):
                self.values.update(self.renew_token(self.values))
            return self.values["access_token"]
        return super().access_token(force=force)

    def request(self, method, path, **kwargs):
        headers = {"x-amz-access-token": self.access_token(), "Accept": "application/json", "User-Agent": "Starrp/1.0"}
        try:
            return requests.request(method, f"{self.host}{path}", headers=headers, timeout=30, **kwargs)
        except requests.RequestException:
            raise BusinessError("A Amazon não respondeu.", code="integration_request") from None

    # --- conexão -------------------------------------------------------------------------------------
    def test(self):
        if not (self.get("client_id") and self.get("client_secret") and self.get("refresh_token")):
            return CheckResult(False, "Informe o client id, o client secret e o token de renovação.")
        try:
            response = self.request("GET", "/sellers/v1/marketplaceParticipations")
        except BusinessError as error:
            return CheckResult(False, str(error))
        if response.status_code in (401, 403):
            return CheckResult(False, "A Amazon recusou o acesso: confira os papéis (roles) do app e a autorização.")
        if not response.ok:
            return CheckResult(False, f"A Amazon respondeu {response.status_code}.")
        rows = _json(response).get("payload") or []
        markets = [r for r in rows if isinstance(r, dict)]
        brazil = next((r for r in markets if (r.get("marketplace") or {}).get("id") == MARKETPLACE_BR), None)
        if brazil is None:
            if self.get("environment") == "sandbox":
                return CheckResult(True, "Credenciais aceitas no sandbox da Amazon.", {"marketplaces": len(markets)})
            return CheckResult(False, "Conectado, mas a conta não vende na Amazon Brasil (A2Q3Y263D00KWC).")
        store = str((brazil.get("storeName") or "")) or str((brazil.get("marketplace") or {}).get("name") or "")
        active = (brazil.get("participation") or {}).get("isParticipating", True)
        warn = "" if active else " Atenção: a participação na loja do Brasil está inativa."
        return CheckResult(True, f"Conectado à Amazon Brasil{f' — {store}' if store else ''}.{warn}",
                           {"store_name": store, "marketplace_id": MARKETPLACE_BR})

    # --- avisos (EventBridge → API destination) ------------------------------------------------------
    def verify_webhook(self, raw_body, headers, payload):
        expected, received = str(self.get("webhook_token") or ""), str(headers.get(TOKEN_HEADER) or "")
        if not (expected and received and hmac.compare_digest(expected.encode(), received.encode())):
            return False
        seller = str(self.get("selling_partner_id") or "").strip()
        detail = payload.get("detail") if isinstance(payload.get("detail"), dict) else {}
        sent_by = _seller_of(detail)
        # Com o ID do vendedor informado, aviso de outra conta não entra nesta integração.
        return not (seller and sent_by and sent_by != seller)

    def webhook_event_id(self, headers, payload, raw_body=b""):
        return str(payload.get("id") or "")

    def webhook_event_type(self, headers, payload):
        detail = payload.get("detail") if isinstance(payload.get("detail"), dict) else {}
        return str(detail.get("NotificationType") or detail.get("notificationType") or payload.get("detail-type") or "")


def _seller_of(detail):
    """O vendedor do aviso, onde a Amazon o põe (varia por tipo de notificação)."""
    for key in ("SellerId", "sellerId", "SellingPartnerId", "sellingPartnerId", "MerchantId"):
        if detail.get(key):
            return str(detail[key])
    inner = detail.get("Payload") or detail.get("payload")
    if isinstance(inner, dict):
        for value in inner.values():
            if isinstance(value, dict):
                for key in ("SellerId", "SellingPartnerId", "MerchantId"):
                    if value.get(key):
                        return str(value[key])
    return ""


def _json(response):
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
