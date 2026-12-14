"""Marketplaces (Mercado Livre, Shopee, Amazon): conexão por token sem login dentro do sistema, renovação guardada
com a linha travada (o token de renovação gira e vale uma vez) e avisos (webhooks) autenticados."""
import hashlib
import hmac
import json
import time
from unittest import mock

from django.test import override_settings
from rest_framework.test import APIClient

from starrp.models import Integration, IntegrationWebhookEvent
from starrp.services import integrations
from starrp.services.integrations import MASK
from starrp.services.integrations.mercadolivre import MercadoLivre

API_URL = "https://api.starrp.example"


class _Response:
    def __init__(self, status, body):
        self.status_code, self._body, self.ok = status, body, 200 <= status < 300

    def json(self):
        return self._body


def _ml(ctx, **fields):
    return Integration.all_objects.create(account=ctx.account, kind="mercadolivre", name="ML", fields={
        "client_id": "123", "client_secret": "sec", "redirect_uri": "https://loja.example/", **fields})


def test_tipos_de_marketplace_aparecem_com_webhook_e_sem_os_campos_do_sistema(ctx):
    types = {t["key"]: t for t in ctx.client().get("/api/v1/integrations/types/").json()}
    for key in ("mercadolivre", "shopee", "amazon"):
        assert types[key]["category"] == "Marketplace" and types[key]["webhooks"] is True
        names = {f["name"] for f in types[key]["fields"]}
        # O token de acesso e a validade são do sistema: nunca são campo do formulário.
        assert "access_token" not in names and "token_expires_at" not in names
    assert types["asaas"]["webhooks"] is True and types["shopify"]["webhooks"] is True


def test_mercado_livre_nao_gasta_o_codigo_no_teste_antes_de_salvar(ctx):
    with mock.patch("starrp.services.integrations.mercadolivre.requests.post") as post:
        body = ctx.client().post("/api/v1/integrations/check/", {"kind": "mercadolivre", "fields": {
            "client_id": "123", "client_secret": "sec", "authorization_code": "TG-abc"}}, format="json").json()
    # O código vale uma vez: trocar sem poder guardar o token perderia a conexão.
    assert body["ok"] is True and "Salve" in body["message"]
    post.assert_not_called()


def test_mercado_livre_sem_codigo_devolve_o_link_de_autorizacao(ctx):
    body = ctx.client().post("/api/v1/integrations/check/", {"kind": "mercadolivre", "fields": {
        "client_id": "123", "client_secret": "sec", "redirect_uri": "https://loja.example/"}}, format="json").json()
    assert body["ok"] is False
    assert body["data"]["authorize_url"].startswith("https://auth.mercadolivre.com.br/authorization?")
    assert "client_id=123" in body["data"]["authorize_url"]


def test_mercado_livre_troca_o_codigo_guarda_o_token_girado_e_esconde_da_tela(ctx):
    integration = _ml(ctx, authorization_code="TG-code")
    token = _Response(200, {"access_token": "APP-1", "refresh_token": "TG-refresh-1", "expires_in": 21600,
                            "user_id": 555})
    me = _Response(200, {"id": 555, "nickname": "LOJA_X", "site_id": "MLB"})
    with mock.patch("starrp.services.integrations.mercadolivre.requests.post", return_value=token) as post, \
            mock.patch("starrp.services.integrations.mercadolivre.requests.request", return_value=me) as get:
        result = ctx.client().post(f"/api/v1/integrations/{integration.pk}/test/").json()

    assert result["ok"] is True and "LOJA_X" in result["message"]
    sent = post.call_args.kwargs["data"]
    assert sent["grant_type"] == "authorization_code" and sent["code"] == "TG-code"
    assert sent["redirect_uri"] == "https://loja.example/"
    assert get.call_args.kwargs["headers"]["Authorization"] == "Bearer APP-1"
    integration.refresh_from_db()
    assert integration.fields["authorization_code"] == ""  # já usado
    assert integration.fields["refresh_token"] == "TG-refresh-1" and integration.fields["seller_id"] == "555"
    assert integration.fields["seller_nickname"] == "LOJA_X"

    shown = ctx.client().get(f"/api/v1/integrations/{integration.pk}/").json()
    assert "access_token" not in shown["fields"] and "seller_id" not in shown["fields"]
    assert shown["fields"]["refresh_token"] == MASK and shown["fields"]["client_secret"] == MASK


def test_mercado_livre_renova_com_o_token_girado_e_salvar_a_tela_mantem(ctx):
    integration = _ml(ctx, refresh_token="TG-old", access_token="APP-old", token_expires_at=int(time.time()) - 10,
                      seller_id="555")
    token = _Response(200, {"access_token": "APP-new", "refresh_token": "TG-new", "expires_in": 21600, "user_id": 555})
    with mock.patch("starrp.services.integrations.mercadolivre.requests.post", return_value=token) as post:
        assert integrations.handler(integration).access_token() == "APP-new"
    assert post.call_args.kwargs["data"] == {"client_id": "123", "client_secret": "sec",
                                             "grant_type": "refresh_token", "refresh_token": "TG-old"}

    # A tela salva sem mexer nos segredos: o token girado e o acesso guardado continuam.
    response = ctx.client().patch(f"/api/v1/integrations/{integration.pk}/", {"fields": {
        "client_id": "123", "client_secret": MASK, "refresh_token": MASK, "authorization_code": "",
        "redirect_uri": "https://loja.example/"}}, format="json")
    assert response.status_code == 200, response.json()
    integration.refresh_from_db()
    assert integration.fields["refresh_token"] == "TG-new" and integration.fields["access_token"] == "APP-new"

    # Código novo (outra conta vendedora): o acesso guardado é descartado.
    ctx.client().patch(f"/api/v1/integrations/{integration.pk}/", {"fields": {
        "client_id": "123", "authorization_code": "TG-outro"}}, format="json")
    integration.refresh_from_db()
    assert "access_token" not in integration.fields and integration.fields["authorization_code"] == "TG-outro"


def test_salvar_a_tela_nao_regrava_o_token_que_um_worker_girou_durante_o_pedido(ctx):
    integration = _ml(ctx, refresh_token="TG-old", seller_id="555")
    original = MercadoLivre.normalize.__func__
    calls = []

    def worker_rotates_meanwhile(cls, values):
        if not calls:  # a 1ª limpeza usa o que o pedido leu; enquanto isso o worker gira o token
            row = Integration.all_objects.get(pk=integration.pk)
            Integration.all_objects.filter(pk=integration.pk).update(fields={**row.fields, "refresh_token": "TG-rotated"})
        calls.append(1)
        return original(cls, values)

    with mock.patch.object(MercadoLivre, "normalize", classmethod(worker_rotates_meanwhile)):
        response = ctx.client().patch(f"/api/v1/integrations/{integration.pk}/", {"fields": {
            "client_id": "123", "refresh_token": MASK}}, format="json")
    assert response.status_code == 200, response.json()
    integration.refresh_from_db()
    assert integration.fields["refresh_token"] == "TG-rotated"


@override_settings(API_URL=API_URL)
def test_webhook_mercado_livre_confere_app_e_vendedor(ctx):
    integration = _ml(ctx)
    url = f"/api/v1/public/webhooks/mercadolivre/{integration.pk}/"
    payload = {"_id": "n-1", "resource": "/orders/2000001", "user_id": 555, "topic": "orders_v2",
               "application_id": 123, "attempts": 1}
    # Antes da primeira conexão não há vendedor para conferir.
    assert APIClient().post(url, payload, format="json").status_code == 503

    integration.fields = {**integration.fields, "seller_id": "555"}
    integration.save(update_fields=["fields"])
    other_seller = APIClient().post(url, {**payload, "user_id": 999}, format="json")
    other_app = APIClient().post(url, {**payload, "application_id": 1}, format="json")
    bad_resource = APIClient().post(url, {**payload, "resource": "https://evil.example/x"}, format="json")
    first = APIClient().post(url, payload, format="json")
    again = APIClient().post(url, {**payload, "attempts": 2}, format="json")

    assert other_seller.status_code == other_app.status_code == bad_resource.status_code == 401
    assert first.status_code == 200 and first.json()["duplicate"] is False
    assert again.json()["duplicate"] is True
    event = IntegrationWebhookEvent.objects.get(integration=integration)
    assert event.event_type == "orders_v2" and event.payload["resource"] == "/orders/2000001"


def _shopee(ctx, **fields):
    return Integration.all_objects.create(account=ctx.account, kind="shopee", name="Shopee", fields={
        "environment": "production", "partner_id": "2001", "partner_key": "pkey", "shop_id": "777", **fields})


def test_shopee_assina_a_troca_do_codigo_e_a_chamada_da_loja(ctx):
    integration = _shopee(ctx, authorization_code="code-1")
    token = _Response(200, {"access_token": "acc-1", "refresh_token": "ref-1", "expire_in": 14400, "error": ""})
    info = _Response(200, {"shop_name": "Loja S", "region": "BR", "error": ""})
    with mock.patch("starrp.services.integrations.shopee.requests.post", return_value=token) as post, \
            mock.patch("starrp.services.integrations.shopee.requests.request", return_value=info) as get, \
            mock.patch("starrp.services.integrations.shopee.time.time", return_value=1_800_000_000):
        result = ctx.client().post(f"/api/v1/integrations/{integration.pk}/test/").json()

    assert result["ok"] is True and "Loja S" in result["message"]
    assert post.call_args.args[0] == "https://partner.shopeemobile.com/api/v2/auth/token/get"
    assert post.call_args.kwargs["json"] == {"code": "code-1", "shop_id": 777, "partner_id": 2001}
    sign = hmac.new(b"pkey", b"2001/api/v2/auth/token/get1800000000", hashlib.sha256).hexdigest()
    assert post.call_args.kwargs["params"]["sign"] == sign
    shop_sign = hmac.new(b"pkey", b"2001/api/v2/shop/get_shop_info1800000000acc-1777", hashlib.sha256).hexdigest()
    assert get.call_args.kwargs["params"]["sign"] == shop_sign
    integration.refresh_from_db()
    assert integration.fields["refresh_token"] == "ref-1" and integration.fields["authorization_code"] == ""


def test_shopee_sem_codigo_devolve_o_link_assinado(ctx):
    body = ctx.client().post("/api/v1/integrations/check/", {"kind": "shopee", "fields": {
        "partner_id": "2001", "partner_key": "pkey", "shop_id": "777",
        "redirect_uri": "https://loja.example/"}}, format="json").json()
    assert body["ok"] is False
    url = body["data"]["authorize_url"]
    assert url.startswith("https://partner.shopeemobile.com/api/v2/shop/auth_partner?") and "sign=" in url


@override_settings(API_URL=API_URL)
def test_webhook_shopee_confere_hmac_da_url_e_do_corpo_e_a_loja(ctx):
    integration = _shopee(ctx)
    path = f"/api/v1/public/webhooks/shopee/{integration.pk}/"
    raw = json.dumps({"shop_id": 777, "code": 3, "timestamp": 1, "data": {"ordersn": "X1"}},
                     separators=(",", ":")).encode()

    def signed(body):
        return hmac.new(b"pkey", f"{API_URL}{path}|".encode() + body, hashlib.sha256).hexdigest()

    refused = APIClient().post(path, raw, content_type="application/json", HTTP_AUTHORIZATION="0" * 64)
    ok = APIClient().post(path, raw, content_type="application/json", HTTP_AUTHORIZATION=signed(raw))
    again = APIClient().post(path, raw, content_type="application/json", HTTP_AUTHORIZATION=signed(raw))
    other = json.dumps({"shop_id": 1, "code": 3, "data": {}}).encode()
    other_shop = APIClient().post(path, other, content_type="application/json", HTTP_AUTHORIZATION=signed(other))

    assert refused.status_code == 401 and other_shop.status_code == 401
    assert ok.status_code == 200 and again.json()["duplicate"] is True
    event = IntegrationWebhookEvent.objects.get(integration=integration)
    assert event.event_type == "order_status" and event.payload["data"]["ordersn"] == "X1"


def _amazon(ctx, **fields):
    return Integration.all_objects.create(account=ctx.account, kind="amazon", name="Amazon", fields={
        "environment": "production", "client_id": "amzn1.application-oa2-client.x", "client_secret": "s",
        "refresh_token": "Atzr|r", **fields})


def test_amazon_testa_a_loja_do_brasil(ctx):
    integration = _amazon(ctx)
    token = _Response(200, {"access_token": "Atza|a", "expires_in": 3600})
    markets = _Response(200, {"payload": [
        {"marketplace": {"id": "ATVPDKIKX0DER", "name": "Amazon.com"}, "participation": {"isParticipating": True}},
        {"marketplace": {"id": "A2Q3Y263D00KWC", "name": "Amazon.com.br"}, "storeName": "Loja A",
         "participation": {"isParticipating": True}},
    ]})
    with mock.patch("starrp.services.integrations.amazon.requests.post", return_value=token) as post, \
            mock.patch("starrp.services.integrations.amazon.requests.request", return_value=markets) as get:
        result = ctx.client().post(f"/api/v1/integrations/{integration.pk}/test/").json()
    assert result["ok"] is True and "Loja A" in result["message"]
    assert post.call_args.kwargs["data"]["grant_type"] == "refresh_token"
    assert get.call_args.args[1] == "https://sellingpartnerapi-na.amazon.com/sellers/v1/marketplaceParticipations"
    assert get.call_args.kwargs["headers"]["x-amz-access-token"] == "Atza|a"
    integration.refresh_from_db()
    assert integration.fields["refresh_token"] == "Atzr|r"  # não gira


def test_webhook_amazon_pelo_eventbridge_confere_token_e_vendedor(ctx):
    token = "token-longo-do-eventbridge-com-mais-de-32-caracteres"
    integration = _amazon(ctx, webhook_token=token, selling_partner_id="A1SELLER")
    url = f"/api/v1/public/webhooks/amazon/{integration.pk}/"
    event = {"version": "0", "id": "evb-1", "detail-type": "ORDER_CHANGE",
             "source": "aws.partner/sellingpartnerapi.amazon/123", "detail": {
                 "NotificationType": "ORDER_CHANGE",
                 "Payload": {"OrderChangeNotification": {"SellerId": "A1SELLER", "AmazonOrderId": "701-1"}}}}
    other = {**event, "id": "evb-2", "detail": {"NotificationType": "ORDER_CHANGE", "Payload": {
        "OrderChangeNotification": {"SellerId": "OUTRO", "AmazonOrderId": "701-2"}}}}

    refused = APIClient().post(url, event, format="json", HTTP_X_STARRP_TOKEN="errado")
    ok = APIClient().post(url, event, format="json", HTTP_X_STARRP_TOKEN=token)
    again = APIClient().post(url, event, format="json", HTTP_X_STARRP_TOKEN=token)
    other_seller = APIClient().post(url, other, format="json", HTTP_X_STARRP_TOKEN=token)

    assert refused.status_code == 401 and other_seller.status_code == 401
    assert ok.status_code == 200 and again.json()["duplicate"] is True
    saved = IntegrationWebhookEvent.objects.get(integration=integration)
    assert saved.provider_event_id == "evb-1" and saved.event_type == "ORDER_CHANGE"
    assert "X-Starrp-Token" not in saved.headers


def test_tarefa_diaria_renova_o_token_parado_da_shopee_e_marca_a_falha(ctx):
    old = int(time.time()) - 6 * 86400
    parada = _shopee(ctx, refresh_token="ref-old", access_token="acc", token_expires_at=int(time.time()) + 3600,
                     token_renewed_at=old)
    recente = Integration.all_objects.create(account=ctx.account, kind="shopee", name="Shopee 2", fields={
        **parada.fields, "token_renewed_at": int(time.time())})
    quebrada = Integration.all_objects.create(account=ctx.account, kind="shopee", name="Shopee 3", fields={
        **parada.fields, "refresh_token": "ref-morto"})

    def answer(url, params, json, timeout):
        if json["refresh_token"] == "ref-morto":
            return _Response(200, {"error": "error_param", "message": "refresh token expired"})
        return _Response(200, {"access_token": "acc-2", "refresh_token": "ref-2", "expire_in": 14400})

    with mock.patch("starrp.services.integrations.shopee.requests.post", side_effect=answer):
        result = integrations.keep_tokens_alive()

    assert result == {"renewed": 1, "failed": 1}
    parada.refresh_from_db()
    recente.refresh_from_db()
    quebrada.refresh_from_db()
    assert parada.fields["refresh_token"] == "ref-2"
    assert recente.fields["refresh_token"] == "ref-old"
    assert quebrada.last_check_ok is False and "refresh token expired" in quebrada.last_check_message
