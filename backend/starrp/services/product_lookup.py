"""Dados de um produto pelo código de barras (EAN/GTIN), para preencher o cadastro.

Ordem: o catálogo da própria conta (avisa que já existe) → Bluesoft Cosmos, se houver chave (a da conta ou a do `.env`;
traz NCM e a foto) → bases abertas, sem chave: Open Beauty Facts (perfumaria e cosméticos), Open Food Facts e Open
Products Facts. A resposta fica guardada por alguns dias, inclusive o "não achei", para não repetir consulta.

A foto só é baixada quando a pessoa pede (`image`), de hosts conhecidos destas bases, sem seguir redirecionamento e com
limite de tamanho: o endereço vem da resposta guardada no servidor, nunca da tela.
"""
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from io import BytesIO
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.core.cache import cache

from starrp.core.errors import BusinessError
from starrp.models import ProductBarcode
from starrp.services import media
from starrp.services.barcodes import ean_check_digit_ok
from starrp.services.market import sources

OPEN_BASES = (("Open Beauty Facts", "world.openbeautyfacts.org"), ("Open Food Facts", "world.openfoodfacts.org"),
              ("Open Products Facts", "world.openproductsfacts.org"))
IMAGE_HOSTS = {"images.openbeautyfacts.org", "images.openfoodfacts.org", "images.openproductsfacts.org",
               "cdn-cosmos.bluesoft.com.br", "api.cosmos.bluesoft.com.br"}
TIMEOUT = 6
# A tela desiste em 20 s: o Cosmos (conexão + leitura) e as bases abertas, juntas, têm de caber nisso.
COSMOS_TIMEOUT, OPEN_DEADLINE = (3, 5), 8
FOUND_FOR, MISSING_FOR = 7 * 24 * 3600, 12 * 3600


def clean_code(value):
    code = "".join(ch for ch in str(value or "") if ch.isdigit())
    if not ean_check_digit_ok(code):
        raise BusinessError("Código de barras inválido: confira os números (EAN/GTIN de 8, 12, 13 ou 14 dígitos).",
                            code="barcode_invalid")
    if code.startswith("2") and len(code) == 13:
        raise BusinessError("Este é um código interno de loja (começa com 2): não existe em bases de produtos.",
                            code="barcode_internal")
    return code


def _own(account, code):
    row = (ProductBarcode.all_objects.filter(account=account, code__in={code, code.lstrip("0"), code.zfill(13)},
                                             deleted_at__isnull=True, variant__deleted_at__isnull=True,
                                             variant__product__deleted_at__isnull=True)
           .select_related("variant__product").first())
    return {"id": str(row.variant.product_id), "name": row.variant.product.name} if row else None


def _cosmos(account, code):
    token = sources._own_token(account, "cosmos")
    if not token:  # a chave da plataforma tem teto por dia, dividido com a precificação
        token = settings.BLUESOFT_COSMOS_TOKEN
        if not token or not sources._take_daily(sources.SOURCES["cosmos"]):
            return None
    body = sources._get("Bluesoft Cosmos", f"https://api.cosmos.bluesoft.com.br/gtins/{code}.json", timeout=COSMOS_TIMEOUT,
                        headers={"X-Cosmos-Token": token}, allow_redirects=False)
    if body.status_code == 404:
        return None
    data = sources._json("Bluesoft Cosmos", body)
    if not isinstance(data, dict) or not data.get("description"):
        return None
    return _result(data["description"], (data.get("brand") or {}).get("name"),
                   (data.get("ncm") or {}).get("code"), data.get("thumbnail"))


def _open(label, host, code):
    body = sources._get(label, f"https://{host}/api/v2/product/{code}.json", timeout=TIMEOUT, allow_redirects=False,
                        params={"fields": "product_name,product_name_pt,generic_name,brands,quantity,image_front_url"})
    if body.status_code != 200:
        return None
    data = sources._json(label, body)
    item = data.get("product") if isinstance(data, dict) else None
    if not isinstance(item, dict):
        return None
    name = item.get("product_name_pt") or item.get("product_name") or item.get("generic_name")
    if not name:
        return None
    # "400 g e": o "e" (℮) é o símbolo europeu de quantidade estimada, não faz parte do nome.
    size = str(item.get("quantity") or "").strip().removesuffix("℮").removesuffix(" e").strip()
    if size and size.casefold() not in str(name).casefold():
        name = f"{name} {size}"
    return _result(name, str(item.get("brands") or "").split(",")[0], "", item.get("image_front_url"))


def _open_bases(code):
    """(achado, alguma falhou): as três ao mesmo tempo, com prazo total; achou em mais de uma, vale a ordem da lista."""
    pool = ThreadPoolExecutor(max_workers=len(OPEN_BASES))
    reads = [pool.submit(_open, label, host, code) for label, host in OPEN_BASES]
    pool.shutdown(wait=False)
    deadline, failed = time.monotonic() + OPEN_DEADLINE, False
    for read in reads:
        try:
            found = read.result(timeout=max(deadline - time.monotonic(), 0))
        except (sources.SourceError, FutureTimeout):
            failed = True  # fora do ar ou lenta: vale a próxima
            continue
        if found:
            return found, failed
    return None, failed


def _result(name, brand, ncm, image):
    ncm = "".join(ch for ch in str(ncm or "") if ch.isdigit())
    parts = urlsplit(str(image or ""))
    # A conta não vê qual base respondeu, como na precificação (`market/sources.PUBLIC`).
    return {"source": sources.PUBLIC["collaborative"], "name": " ".join(str(name).split())[:180], "brand": " ".join(str(brand or "").split())[:80],
            "ncm": ncm if len(ncm) == 8 else "",
            "image_url": str(image) if parts.scheme == "https" and parts.hostname in IMAGE_HOSTS else ""}


def _external(account, code):
    # Chave por conta: quem tem a própria chave do Cosmos acha mais do que quem só usa as bases abertas.
    key = f"product-lookup:{account.pk}:{code}"
    kept = cache.get(key)
    if kept is not None:
        return kept or None
    found, failed = None, False
    try:
        found = _cosmos(account, code)
    except sources.SourceError:
        failed = True  # fora do ar: segue nas bases abertas, e não guarda o "não achei"
    if not found:
        found, down = _open_bases(code)
        failed = failed or down
    if found or not failed:
        cache.set(key, found or {}, FOUND_FOR if found else MISSING_FOR)
    return found


def lookup(account, value):
    """{"code", "existing": produto da conta ou None, "found": dados da base ou None}."""
    code = clean_code(value)
    existing = _own(account, code)
    return {"code": code, "existing": existing, "found": None if existing else _external(account, code)}


class _Upload(BytesIO):
    name = "produto.jpg"


def image(account, user, value):
    """Baixa a foto do produto achado e guarda no acervo da conta (as mesmas conferências de um envio)."""
    code = clean_code(value)
    found = _external(account, code)
    if not found or not found["image_url"]:
        raise BusinessError("Esta base não tem foto do produto.", code="lookup_no_image")
    try:
        with requests.get(found["image_url"], timeout=TIMEOUT, stream=True, allow_redirects=False,
                          headers={"User-Agent": sources.USER_AGENT}) as response:
            if response.status_code != 200:
                raise BusinessError("A foto não está disponível na base de produtos.", code="lookup_no_image")
            data = response.raw.read(media.MAX_BYTES + 1, decode_content=True)
    except requests.RequestException:
        raise BusinessError("A base de produtos não respondeu. Tente de novo em instantes.", code="lookup_down") from None
    return media.store_upload(account, user, _Upload(data), alt=found["name"])
