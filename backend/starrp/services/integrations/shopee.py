"""Shopee (marketplace). Docs: https://open.shopee.com/developer-guide/736 (Brasil — Jornada do Desenvolvedor)

Sem login dentro do sistema: o lojista usa o PRÓPRIO app da Open Platform (Partner ID e Partner Key), informa o
Shop ID da loja e o código de autorização (o `code=` do endereço de volta depois de autorizar o app com a conta da
loja) — ou um token de renovação que já tenha. Como o link de autorização da Shopee precisa ser assinado com a Partner
Key, o "Testar conexão" sem código devolve esse link já assinado (vale 5 minutos).

Toda chamada é assinada: HMAC-SHA256(partner_key, partner_id + caminho + timestamp [+ access_token + shop_id]).
O acesso vale 4 h e o token de renovação GIRA a cada uso e morre com 30 dias parado: a troca só acontece com a
integração salva e a linha travada, e a tarefa diária renova as paradas (`keep_alive_days`).

Push (avisos): a Shopee assina com `Authorization` = HMAC-SHA256(partner_key, URL do push + "|" + corpo). O endereço
assinado é o que está cadastrado no app — o mesmo que a tela mostra.
"""
import hashlib
import hmac
import re
import time
from urllib.parse import urlencode

import requests

from starrp.core.errors import BusinessError

from .base import CheckResult, Field, IntegrationType, Purpose, RenewableToken, register

#: Só estes hosts (a chamada leva a Partner Key na assinatura: outro host seria SSRF e vazaria o acesso).
HOSTS = {
    "production": "https://partner.shopeemobile.com",
    "production_br": "https://openplatform.shopee.com.br",
    "test": "https://partner.test-stable.shopeemobile.com",
}
#: Avisos mais usados (o resto fica como `code_N`).
PUSH_CODES = {3: "order_status", 4: "order_trackingno"}


@register
class Shopee(RenewableToken, IntegrationType):
    key = "shopee"
    label = "Shopee"
    description = "Marketplace: pedidos entram como vendas, e produtos, preços e estoque vão para a Shopee."
    category = "Marketplace"
    icon = "pi pi-shopping-cart"
    logo = "/integrations/shopee.svg"
    docs_url = "https://open.shopee.com/developer-guide/736"
    available = False  # conexão, renovação do token e avisos; pedidos e estoque nas próximas fases
    supports_webhooks = True
    webhook_secret_field = "partner_key"
    keep_alive_days = 5
    fields = (
        Field("environment", "Ambiente", "select", required=True, default="production",
              options=(("production", "Produção (partner.shopeemobile.com)"),
                       ("production_br", "Produção — Brasil (openplatform.shopee.com.br)"),
                       ("test", "Testes (test-stable)")),
              help="O host que o seu app usa na Open Platform (App Management). Na dúvida, o primeiro."),
        Field("partner_id", "Partner ID", "text", required=True, placeholder="2001234",
              help="Open Platform → App Management → o seu app. O app é da sua conta: o sistema não tem um app próprio."),
        Field("partner_key", "Partner Key", "secret", required=True,
              help="A chave do app. Assina as chamadas e confere os avisos (push) da Shopee."),
        Field("shop_id", "Shop ID", "text", required=True, placeholder="123456789",
              help="O id da loja: vem no endereço de volta da autorização (shop_id=)."),
        Field("redirect_uri", "Endereço de volta da autorização", "url", placeholder="https://www.sualoja.com.br/",
              help="Um endereço do domínio cadastrado no app. Só serve para montar o link de autorização."),
        Field("authorization_code", "Código de autorização", "secret",
              help="Clique em \"Testar conexão\" para receber o link de autorização, abra com a conta da loja, aceite "
                   "e copie o code= do endereço de volta. Vale uma vez e por poucos minutos: salve logo depois."),
        Field("refresh_token", "Token de renovação (opcional)", "secret",
              help="Só se já tiver um. O sistema troca e guarda o novo a cada renovação."),
        Field("store", "Filial dos pedidos", "relation", relation="/stores/",
              help="Os pedidos da Shopee entram como vendas desta filial."),
    )
    purposes = (
        Purpose("import_orders", "Trazer os pedidos como vendas", default=True,
                rules=("min_amount", "max_amount", "require_customer", "require_document")),
        Purpose("sync_products", "Enviar produtos e preços", rules=("stores", "product_categories")),
        Purpose("sync_stock", "Enviar o estoque", default=True, rules=("stores", "product_categories")),
    )
    state_fields = ("access_token", "token_expires_at", "token_renewed_at", "shop_name")
    state_resets = ("environment", "partner_id", "shop_id", "authorization_code", "refresh_token")

    @classmethod
    def normalize(cls, values):
        return {**values, "partner_id": re.sub(r"\D", "", str(values.get("partner_id") or "")),
                "shop_id": re.sub(r"\D", "", str(values.get("shop_id") or ""))}

    @property
    def host(self):
        return HOSTS.get(self.get("environment"), HOSTS["production"])

    def sign(self, path, timestamp, access_token="", shop_id=""):
        base = f"{self.get('partner_id')}{path}{timestamp}{access_token}{shop_id}"
        return hmac.new(str(self.get("partner_key") or "").encode(), base.encode(), hashlib.sha256).hexdigest()

    def authorize_url(self):
        path, ts = "/api/v2/shop/auth_partner", int(time.time())
        query = {"partner_id": self.get("partner_id"), "timestamp": ts, "sign": self.sign(path, ts),
                 "redirect": self.get("redirect_uri") or ""}
        return f"{self.host}{path}?{urlencode(query)}"

    # --- token ---------------------------------------------------------------------------------------
    def renew_token(self, values):
        partner_id, shop_id = int(values.get("partner_id") or 0), int(values.get("shop_id") or 0)
        if values.get("authorization_code"):
            path, body = "/api/v2/auth/token/get", {"code": values["authorization_code"], "shop_id": shop_id,
                                                    "partner_id": partner_id}
        elif values.get("refresh_token"):
            path, body = "/api/v2/auth/access_token/get", {"refresh_token": values["refresh_token"], "shop_id": shop_id,
                                                           "partner_id": partner_id}
        else:
            raise BusinessError("Shopee: informe o código de autorização da loja.", code="integration_token")
        ts = int(time.time())
        query = {"partner_id": partner_id, "timestamp": ts, "sign": self.sign(path, ts)}
        try:
            response = requests.post(f"{self.host}{path}", params=query, json=body, timeout=20)
        except requests.RequestException:
            raise BusinessError("Shopee: o serviço de autorização não respondeu.", code="integration_token") from None
        data = _json(response)
        if not response.ok or data.get("error") or not data.get("access_token"):
            reason = str(data.get("message") or data.get("error") or response.status_code)
            raise BusinessError(f"Shopee recusou a autorização: {reason[:160]}. Se o código já foi usado ou venceu, "
                                "gere outro pelo \"Testar conexão\".", code="integration_token")
        return {
            "access_token": data["access_token"],
            "refresh_token": data.get("refresh_token") or values.get("refresh_token", ""),
            "token_expires_at": ts + int(data.get("expire_in") or 14400),
            "authorization_code": "",  # vale uma vez: já foi trocado
        }

    def request(self, method, path, params=None, **kwargs):
        token, ts = self.access_token(), int(time.time())
        shop_id = self.get("shop_id")
        query = {**(params or {}), "partner_id": self.get("partner_id"), "timestamp": ts, "access_token": token,
                 "shop_id": shop_id, "sign": self.sign(path, ts, token, shop_id)}
        try:
            return requests.request(method, f"{self.host}{path}", params=query, timeout=20, **kwargs)
        except requests.RequestException:
            raise BusinessError("A Shopee não respondeu.", code="integration_request") from None

    # --- conexão -------------------------------------------------------------------------------------
    def test(self):
        if not (self.get("partner_id") and self.get("partner_key") and self.get("shop_id")):
            return CheckResult(False, "Informe o Partner ID, a Partner Key e o Shop ID.")
        if not (self.token_valid(self.values) or self.get("authorization_code") or self.get("refresh_token")):
            url = self.authorize_url()
            return CheckResult(False, "Falta o código de autorização. Abra este link (vale 5 minutos) com a conta da loja, "
                                      f"aceite e cole o code= do endereço de volta: {url}", {"authorize_url": url})
        if self.integration is None and not self.token_valid(self.values):
            return CheckResult(True, "Dados conferidos. Salve a integração: o código é trocado uma vez só, ao salvar, "
                                     "e depois use \"Testar\" na lista.")
        try:
            response = self.request("GET", "/api/v2/shop/get_shop_info")
        except BusinessError as error:
            return CheckResult(False, str(error))
        data = _json(response)
        if response.status_code in (401, 403) or str(data.get("error") or "").startswith(("error_auth", "invalid_acce")):
            return CheckResult(False, "Acesso recusado pela Shopee: gere outro código de autorização.")
        if not response.ok or data.get("error"):
            return CheckResult(False, f"A Shopee respondeu: {str(data.get('message') or data.get('error') or response.status_code)[:160]}.")
        name, region = str(data.get("shop_name") or ""), str(data.get("region") or "")
        if self.integration is not None and name:
            self.remember(shop_name=name)
        warn = "" if region in ("", "BR") else f" Atenção: a loja é da região {region}, não do Brasil."
        return CheckResult(True, f"Conectado à loja {name or self.get('shop_id')} da Shopee.{warn}",
                           {"shop_name": name, "region": region})

    # --- avisos (push) -------------------------------------------------------------------------------
    def verify_webhook(self, raw_body, headers, payload):
        from . import webhook_url

        key, received = str(self.get("partner_key") or ""), str(headers.get("Authorization") or "").strip()
        url = webhook_url(self.integration) if self.integration is not None else None
        if not (key and received and url):
            return False
        expected = hmac.new(key.encode(), url.encode() + b"|" + raw_body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected.encode(), received.lower().encode()):
            return False
        # A mesma Partner Key assina todas as lojas do app: aviso de OUTRA loja não entra nesta integração.
        shop = payload.get("shop_id")
        return shop in (None, "") or str(shop) == str(self.get("shop_id") or "")

    def webhook_event_id(self, headers, payload, raw_body=b""):
        # A Shopee não manda id da entrega: a identidade é o corpo assinado (a reentrega manda o mesmo corpo).
        return hashlib.sha256(raw_body).hexdigest() if raw_body else ""

    def webhook_event_type(self, headers, payload):
        code = payload.get("code")
        if code in (None, ""):
            return ""
        try:
            return PUSH_CODES.get(int(code), f"code_{int(code)}")
        except (TypeError, ValueError):
            return ""


def _json(response):
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
