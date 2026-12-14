"""Mercado Livre (marketplace). Docs: https://developers.mercadolivre.com.br/pt_br/autenticacao-e-autorizacao

Sem login dentro do sistema: o lojista cria o PRÓPRIO app no DevCenter e informa aqui o App ID, a chave secreta e
o código de autorização (TG-..., o `code=` do endereço depois de aceitar o app com a conta vendedora) — ou um token
de renovação que já tenha. O sistema troca o código uma vez e daí renova sozinho o acesso (vale 6 h); o token de
renovação GIRA a cada uso, por isso a troca só acontece com a integração salva e a linha travada (`RenewableToken`).

Avisos (notificações): o Mercado Livre não assina a entrega. A entrega só é aceita se o `application_id` é o App ID
daqui e o `user_id` é a conta vendedora conectada; e o conteúdo nunca é confiado — o aviso só diz QUAL recurso mudou
(`resource`: /orders/123), que é lido de novo na API com o token. O Mercado Livre exige resposta em até 500 ms: o
webhook só grava o evento.
"""
import hashlib
import re
import time
from urllib.parse import urlencode

import requests

from starrp.core.errors import BusinessError

from .base import CheckResult, Field, IntegrationType, Purpose, RenewableToken, register

API = "https://api.mercadolibre.com"
AUTH = "https://auth.mercadolivre.com.br/authorization"
RESOURCE = re.compile(r"^/[A-Za-z0-9_\-/.]{1,200}$")


@register
class MercadoLivre(RenewableToken, IntegrationType):
    key = "mercadolivre"
    label = "Mercado Livre"
    description = "Marketplace: pedidos entram como vendas, e anúncios, preços e estoque vão para o Mercado Livre."
    category = "Marketplace"
    icon = "pi pi-shop"
    logo = "/integrations/mercadolivre.png"
    docs_url = "https://developers.mercadolivre.com.br/pt_br/crie-uma-aplicacao-no-mercado-livre"
    available = False  # conexão, renovação do token e avisos; pedidos e estoque nas próximas fases
    supports_webhooks = True
    # Renova a cada 30 dias mesmo parado: o token de renovação do Mercado Livre vence com 6 meses sem uso.
    keep_alive_days = 30
    fields = (
        Field("client_id", "App ID", "text", required=True, placeholder="1234567890123456",
              help="DevCenter → Minhas aplicações → o seu app. O app é da sua conta: o sistema não tem um app próprio."),
        Field("client_secret", "Chave secreta (Secret Key)", "secret", required=True),
        Field("redirect_uri", "URI de redirecionamento do app", "url", placeholder="https://www.sualoja.com.br/",
              help="A mesma cadastrada no app. Só é usada para trocar o código de autorização."),
        Field("authorization_code", "Código de autorização (TG-...)", "secret", placeholder="TG-...",
              help="Abra auth.mercadolivre.com.br/authorization?response_type=code&client_id=SEU_APP_ID&redirect_uri="
                   "SUA_URI com a conta vendedora, aceite e copie o code= do endereço. Vale uma vez e por poucos "
                   "minutos: salve logo depois de colar. Deixe o PKCE desligado no app."),
        Field("refresh_token", "Token de renovação (opcional)", "secret", placeholder="TG-...",
              help="Só se já tiver um (de outra integração). O sistema troca e guarda o novo a cada renovação."),
        Field("store", "Filial dos pedidos", "relation", relation="/stores/",
              help="Os pedidos do Mercado Livre entram como vendas desta filial."),
    )
    purposes = (
        Purpose("import_orders", "Trazer os pedidos como vendas", default=True,
                rules=("min_amount", "max_amount", "require_customer", "require_document")),
        Purpose("sync_products", "Enviar anúncios e preços", rules=("stores", "product_categories")),
        Purpose("sync_stock", "Enviar o estoque", default=True, rules=("stores", "product_categories")),
    )
    state_fields = ("access_token", "token_expires_at", "token_renewed_at", "seller_id", "seller_nickname")
    state_resets = ("client_id", "authorization_code", "refresh_token")

    @classmethod
    def normalize(cls, values):
        return {**values, "client_id": re.sub(r"\D", "", str(values.get("client_id") or ""))}

    # --- token ---------------------------------------------------------------------------------------
    def authorize_url(self):
        query = {"response_type": "code", "client_id": self.get("client_id") or "SEU_APP_ID"}
        if self.get("redirect_uri"):
            query["redirect_uri"] = self.get("redirect_uri")
        return f"{AUTH}?{urlencode(query)}"

    def renew_token(self, values):
        base = {"client_id": values.get("client_id"), "client_secret": values.get("client_secret")}
        if values.get("authorization_code"):
            data = {**base, "grant_type": "authorization_code", "code": values["authorization_code"],
                    "redirect_uri": values.get("redirect_uri") or ""}
        elif values.get("refresh_token"):
            data = {**base, "grant_type": "refresh_token", "refresh_token": values["refresh_token"]}
        else:
            raise BusinessError("Mercado Livre: informe o código de autorização (TG-...).", code="integration_token")
        try:
            response = requests.post(f"{API}/oauth/token", data=data, timeout=20,
                                     headers={"Accept": "application/json"})
        except requests.RequestException:
            raise BusinessError("Mercado Livre: o serviço de autorização não respondeu.",
                                code="integration_token") from None
        body = _json(response)
        if not response.ok or not body.get("access_token"):
            reason = str(body.get("error_description") or body.get("message") or body.get("error") or response.status_code)
            hint = (" Gere outro código de autorização (o anterior já foi usado ou venceu)."
                    if body.get("error") == "invalid_grant" else "")
            raise BusinessError(f"Mercado Livre recusou a autorização: {reason[:160]}.{hint}", code="integration_token")
        return {
            "access_token": body["access_token"],
            "refresh_token": body.get("refresh_token") or values.get("refresh_token", ""),
            "token_expires_at": int(time.time()) + int(body.get("expires_in") or 21600),
            "authorization_code": "",  # vale uma vez: já foi trocado
            "seller_id": str(body.get("user_id") or values.get("seller_id") or ""),
        }

    def request(self, method, path, **kwargs):
        headers = {"Authorization": f"Bearer {self.access_token()}", "Accept": "application/json"}
        try:
            return requests.request(method, f"{API}{path}", headers=headers, timeout=20, **kwargs)
        except requests.RequestException:
            raise BusinessError("Mercado Livre não respondeu.", code="integration_request") from None

    # --- conexão -------------------------------------------------------------------------------------
    def test(self):
        if not (self.get("client_id") and self.get("client_secret")):
            return CheckResult(False, "Informe o App ID e a chave secreta.")
        connected = self.token_valid(self.values) or self.get("authorization_code") or self.get("refresh_token")
        if not connected:
            return CheckResult(False, "Falta o código de autorização. Abra com a conta vendedora, aceite e cole o code= "
                                      f"do endereço de volta: {self.authorize_url()}", {"authorize_url": self.authorize_url()})
        if self.integration is None and not self.token_valid(self.values):
            return CheckResult(True, "Dados conferidos. Salve a integração: o código é trocado uma vez só, ao salvar, "
                                     "e depois use \"Testar\" na lista.")
        try:
            response = self.request("GET", "/users/me")
        except BusinessError as error:
            return CheckResult(False, str(error))
        if response.status_code in (401, 403):
            return CheckResult(False, "Token recusado pelo Mercado Livre: gere outro código de autorização.")
        if not response.ok:
            return CheckResult(False, f"O Mercado Livre respondeu {response.status_code}.")
        me = _json(response)
        seller, nickname = str(me.get("id") or ""), str(me.get("nickname") or "")
        if self.integration is not None and seller:
            self.remember(seller_id=seller, seller_nickname=nickname)
        site = me.get("site_id") or ""
        warn = "" if site in ("", "MLB") else f" Atenção: a conta é do site {site}, não do Brasil (MLB)."
        return CheckResult(True, f"Conectado à conta {nickname or seller} do Mercado Livre.{warn}",
                           {"seller_id": seller, "nickname": nickname, "site_id": site})

    # --- avisos --------------------------------------------------------------------------------------
    @property
    def webhook_ready(self):
        # Sem segredo na entrega: pronto quando dá para conferir app e vendedor (depois da primeira conexão).
        return bool(self.get("client_id") and self.get("seller_id"))

    def verify_webhook(self, raw_body, headers, payload):
        return (str(payload.get("application_id") or "") == str(self.get("client_id") or "")
                and str(payload.get("user_id") or "") == str(self.get("seller_id") or "")
                and bool(payload.get("topic")) and bool(RESOURCE.match(str(payload.get("resource") or ""))))

    def webhook_event_id(self, headers, payload, raw_body=b""):
        # O `_id` não é assinado: a identidade junta id, tópico e recurso — forjar um id não "ocupa" o aviso real.
        parts = (str(payload.get("_id") or ""), str(payload.get("topic") or ""), str(payload.get("resource") or ""))
        return hashlib.sha256("\n".join(parts).encode()).hexdigest() if parts[0] else ""

    def webhook_event_type(self, headers, payload):
        return str(payload.get("topic") or "")


def _json(response):
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
