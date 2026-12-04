from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from starrp.core.tenant import tenant_context
from starrp.models import CashRegister, PaymentMethod, Role, StoreRule, UserProfile
from starrp.services import catalog
from starrp.services.provisioning import create_account


class Ctx:
    """Uma conta pronta (via provisionamento real) e clientes autenticados."""

    def __init__(self, name="Loja Teste"):
        self.account, self.store, self.admin = create_account(
            name=name, admin_username=f"admin-{name}".replace(" ", "").lower(), admin_password="senha123"
        )
        # Conta de teste sem o teste grátis de 7 dias (que libera todos os módulos): os testes escolhem os
        # módulos em `extra_modules`. O teste grátis tem os testes próprios (test_signup_trial.py).
        type(self.account).objects.filter(pk=self.account.pk).update(trial_ends_at=None)
        self.account.trial_ends_at = None
        self.register = CashRegister.all_objects.get(store=self.store)
        # A maioria dos testes cobra sem abrir caixa (comissão, cupom, financeiro...): o "exige caixa
        # aberto" fica desligado aqui; os testes de caixa ligam (`ctx.require_cash()`).
        StoreRule.all_objects.filter(pk=self.store.rule_id).update(require_open_cash_session=False)
        self.store.refresh_from_db()
        self.methods = {m.kind: m for m in PaymentMethod.all_objects.filter(account=self.account)}

    def client(self, user=None, store="default"):
        """`store=None` não manda X-Store-ID (a API decide pela loja padrão/única)."""
        client = APIClient()
        token = RefreshToken.for_user(user or self.admin).access_token
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"}
        store = self.store if store == "default" else store
        if store is not None:
            headers["HTTP_X_STORE_ID"] = str(store.pk)
        client.credentials(**headers)
        return client

    def require_cash(self):
        StoreRule.all_objects.filter(pk=self.store.rule_id).update(require_open_cash_session=True)
        self.store.refresh_from_db()

    def link(self, user, register=None):
        """Vincula o operador ao caixa (um por caixa, um caixa por usuário)."""
        register = register or self.register
        register.operator = user
        register.save(update_fields=["operator"])
        return register

    def user(self, username, role_code, stores=None, **profile):
        """Usuário com acesso às `stores` (padrão: a loja do contexto)."""
        user = get_user_model().objects.create_user(username, password="senha123", first_name=username.title())
        role = Role.all_objects.get(account=self.account, code=role_code)
        created = UserProfile.all_objects.create(account=self.account, user=user, role=role, **profile)
        if not profile.get("all_stores"):
            created.stores.set(stores if stores is not None else [self.store])
        return user

    def user_role(self, code):
        return Role.all_objects.get(account=self.account, code=code)

    VARIANT_FIELDS = ("promotional_price", "scale_code", "min_stock")

    def product(self, name="Camiseta", price="50.00", barcode=None, **fields):
        """Produto simples; devolve a VARIANTE (é ela que se vende e estoca)."""
        extra = {k: fields.pop(k) for k in self.VARIANT_FIELDS if k in fields}
        variant = catalog.create_simple(
            self.account.id, self.admin, name=name, sku=fields.pop("sku", name.upper()[:10]), price=Decimal(price),
            barcodes=[barcode] if barcode else [], **fields,
        )
        for key, value in extra.items():
            setattr(variant, key, value)
        if extra:
            variant.save()
        return variant

    def tenant(self):
        return tenant_context(self.account)


@pytest.fixture(autouse=True)
def _clean_cache():
    """Contadores de tentativas (services/attempts.py) e afins não passam de um teste para outro."""
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def _clean_tenant():
    """Quem chama a ponte da Cosmos direto deixa conta, filiais e vendedor no contexto: não passam ao próximo teste."""
    from starrp.core.tenant import clear_current_account

    clear_current_account()
    yield
    clear_current_account()


@pytest.fixture(autouse=True)
def _private_files(settings, tmp_path):
    """Certificados (pasta privada) de cada teste numa pasta temporária, nunca em backend/private."""
    settings.PRIVATE_MEDIA_ROOT = tmp_path / "private"


@pytest.fixture(autouse=True)
def _no_search_service(settings):
    """O serviço de busca do `.env` de quem roda os testes não entra: quem testa o serviço liga ele."""
    settings.SHOPPING_SEARCH_URL, settings.SHOPPING_SEARCH_TOKEN = "", ""
    settings.BRIGHTDATA_API_KEY, settings.BRIGHTDATA_ZONE = "", ""
    settings.OPENAI_API_KEY = ""  # nenhum teste chama o modelo de verdade
    settings.GOOGLE_ADS_CLIENT_ID = settings.GOOGLE_ADS_CLIENT_SECRET = settings.GOOGLE_ADS_REFRESH_TOKEN = ""
    settings.GOOGLE_ADS_CUSTOMER_ID = settings.GOOGLE_ADS_LOGIN_CUSTOMER_ID = settings.GOOGLE_ADS_DEVELOPER_TOKEN = ""


@pytest.fixture
def ctx(db):
    return Ctx()


@pytest.fixture
def other(db):
    return Ctx(name="Outra Loja")
