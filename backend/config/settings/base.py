"""Settings comuns. `DJANGO_ENV` (development | production) é a ÚNICA chave do
DEBUG: no StarChef `DJANGO_ENV` e `DJANGO_DEBUG` divergiam e quebravam o login."""
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from celery.schedules import crontab
from corsheaders.defaults import default_headers
from decouple import Csv, config

BASE_DIR = Path(__file__).resolve().parents[2]

ENVIRONMENT = config("DJANGO_ENV", default="development")
if ENVIRONMENT not in {"development", "production"}:
    raise RuntimeError(f"DJANGO_ENV inválido: {ENVIRONMENT!r} (use development ou production)")
DEBUG = ENVIRONMENT == "development"

SECRET_KEY = config("DJANGO_SECRET_KEY", default="unsafe-dev-key")
ALLOWED_HOSTS = [*config("DJANGO_ALLOWED_HOSTS", default="localhost,127.0.0.1", cast=Csv()), "localhost", "127.0.0.1"]

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "corsheaders",
    "drf_spectacular",
    "channels",
    "simple_history",
    "starrp",
]

MIDDLEWARE = [
    "starrp.core.envelope.ApiErrorEnvelopeMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Guarda a requisição: o histórico pega o usuário (o DRF autentica o JWT e põe em request.user).
    "simple_history.middleware.HistoryRequestMiddleware",
    "starrp.core.middleware.TenantMiddleware",
    # Depois do tenant: a deduplicação é por conta.
    "starrp.core.idempotency.IdempotencyMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
WSGI_APPLICATION = "config.wsgi.application"
LOGIN_URL = "/admin/login/"
FRONTEND_URL = config("FRONTEND_URL", default="http://localhost:5173").rstrip("/")
# Origem pública que provedores externos usam para chamar a API. O deploy serve
# frontend e /api na mesma origem; uma origem separada pode ser informada em API_URL.
API_URL = (config("API_URL", default="") or FRONTEND_URL).rstrip("/")
_api_url = urlsplit(API_URL)
if _api_url.scheme not in {"http", "https"} or not _api_url.netloc or _api_url.path not in {"", "/"}:
    raise RuntimeError("API_URL deve ser uma origem absoluta, sem caminho (ex.: https://app.exemplo.com).")
if not DEBUG and _api_url.scheme != "https":
    raise RuntimeError("API_URL deve usar HTTPS em produção para receber webhooks.")

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

# O ambiente decide o banco. Credenciais de Postgres podem continuar no .env
# local sem fazer o desenvolvimento sair silenciosamente do SQLite.
if ENVIRONMENT == "production":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": config("POSTGRES_DB", default=""),
            "USER": config("POSTGRES_USER", default="starrp"),
            "PASSWORD": config("POSTGRES_PASSWORD", default="starrp"),
            "HOST": config("POSTGRES_HOST", default="localhost"),
            "PORT": config("POSTGRES_PORT", default="5432"),
            "CONN_MAX_AGE": config("POSTGRES_CONN_MAX_AGE", default=60, cast=int),
            "CONN_HEALTH_CHECKS": True,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": str(BASE_DIR / config("SQLITE_DB_NAME", default="db.sqlite3")),
            "OPTIONS": {"timeout": 30, "transaction_mode": "IMMEDIATE"},
        }
    }

REDIS_URL = config("REDIS_URL", default="")
if REDIS_URL:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels_redis.core.RedisChannelLayer", "CONFIG": {"hosts": [REDIS_URL]}}}
    CELERY_BROKER_URL = config("CELERY_BROKER_URL", default=REDIS_URL)
    CELERY_TASK_ALWAYS_EAGER = False
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    CELERY_BROKER_URL = "memory://"
    CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
# Sem Redis não há worker: a leitura de preço pedida pela tela roda numa thread, para não travar a requisição.
PRICE_READ_IN_THREAD = not REDIS_URL
# Rodadas (precificação e SEO): o tamanho do lote e os segundos de pausa entre um lote e outro.
PRICE_BATCH_SIZE = config("PRICE_BATCH_SIZE", default=10, cast=int)
PRICE_BATCH_PAUSE = config("PRICE_BATCH_PAUSE", default=30, cast=int)
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_TIMEZONE = "America/Sao_Paulo"
CELERY_BEAT_SCHEDULE = {
    # Notas de entrada (DF-e): a SEFAZ bloqueia quem consulta antes de 1 hora sem novidade.
    "sync-dfe": {"task": "starrp.sync_dfe", "schedule": 60 * 65},
    # Cosmos: varredura da supervisão (cadastros com erro, descontos e cancelamentos fora do padrão).
    "cosmos-supervision": {"task": "starrp.cosmos_supervision", "schedule": 60 * 30},
    # Cosmos: resumo do dia anterior para quem supervisiona (não gasta tokens).
    "cosmos-daily-digest": {"task": "starrp.cosmos_daily_digest", "schedule": crontab(hour=7, minute=0)},
    # Cosmos: tarefas em segundo plano — dispara as agendadas e retoma as que o worker largou (services/cosmos/work.py).
    "cosmos-tasks-tick": {"task": "starrp.cosmos_tasks_tick", "schedule": 60},
    # Precificação: de hora em hora lê a próxima leva de cada conta (a frequência por produto é da conta).
    "price-tracking": {"task": "starrp.price_tracking", "schedule": crontab(minute=20)},
    # Financeiro: contas recorrentes geram o título do mês (lead_days antes do vencimento).
    "recurring-titles": {"task": "starrp.recurring_titles", "schedule": crontab(hour=6, minute=10)},
    # Limpeza: idempotência antiga, tokens JWT vencidos e pedidos de senha vencidos (services/housekeeping.py).
    "housekeeping": {"task": "starrp.housekeeping", "schedule": crontab(hour=3, minute=40)},
    # Integrações: renova os tokens dos marketplaces que morrem parados (Shopee: 30 dias sem uso).
    "integration-tokens": {"task": "starrp.integration_tokens", "schedule": crontab(hour=4, minute=10)},
    # RH: "Em férias" / "Afastado" / "Ativo" pelas datas das férias e afastamentos (services/leave.py).
    "hr-daily": {"task": "starrp.hr_daily", "schedule": crontab(hour=0, minute=15)},
    # Agenda: lembrete dos eventos e o aviso de prazo das tarefas (services/agenda.py, services/boards.py).
    "agenda-reminders": {"task": "starrp.agenda_reminders", "schedule": crontab(minute="*/5")},
    # Fidelidade: escreve no extrato o crédito e os pontos que venceram (services/wallet.py).
    "expire-loyalty": {"task": "starrp.expire_loyalty", "schedule": crontab(hour=0, minute=25)},
    # Mensagens do dia ao cliente (E-mail SMTP / StarChats): lembretes de vencimento e avisos de atraso
    # (services/customer_messages.py), crédito a vencer e convite para voltar (services/loyalty_messages.py).
    "customer-reminders": {"task": "starrp.customer_reminders", "schedule": crontab(hour=9, minute=0)},
}
# Dias que a resposta de uma escrita com Idempotency-Key fica guardada (a fila offline do PDV reenvia dentro disso).
IDEMPOTENCY_KEEP_DAYS = config("IDEMPOTENCY_KEEP_DAYS", default=30, cast=int)

REST_FRAMEWORK = {
    # IP do cliente = REMOTE_ADDR (S-20). Atrás do nginx, o uvicorn já troca pelo X-Forwarded-For SÓ quando a
    # conexão vem do nginx (FORWARDED_ALLOW_IPS): um container qualquer forjando o cabeçalho não muda o IP.
    "NUM_PROXIES": 0,
    "DEFAULT_AUTHENTICATION_CLASSES": ("starrp.core.authentication.CookieJWTAuthentication",),
    "DEFAULT_PERMISSION_CLASSES": (
        "rest_framework.permissions.IsAuthenticated",
        "starrp.core.permissions.HasAccount",
        "starrp.core.permissions.HasModule",
        "starrp.core.permissions.HasViewPermission",
    ),
    "DEFAULT_PARSER_CLASSES": (
        "starrp.core.parsers.ObjectJSONParser",
        "rest_framework.parsers.FormParser",
        "rest_framework.parsers.MultiPartParser",
    ),
    "DEFAULT_PAGINATION_CLASS": "starrp.core.pagination.StandardPagination",
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "starrp.core.ordering.ColumnOrderingFilter",
    ),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "starrp.core.exceptions.api_exception_handler",
    # Limite só para anônimos: usuário logado não tem limite. Login e redefinição de senha usam
    # starrp.core.throttling.AnonScopedRateThrottle (que também libera quem está logado).
    "DEFAULT_THROTTLE_CLASSES": ("rest_framework.throttling.AnonRateThrottle",),
    "DEFAULT_THROTTLE_RATES": {
        "anon": config("THROTTLE_RATE_ANON", default="60/min"),
        "login": config("THROTTLE_RATE_LOGIN", default="10/min"),
        "password_reset": config("THROTTLE_RATE_PASSWORD_RESET", default="5/min"),
        "register": config("THROTTLE_RATE_REGISTER", default="5/hour"),
        # Envio de candidatura pelo "Trabalhe conosco" (público): por IP.
        "careers": config("THROTTLE_RATE_CAREERS", default="10/hour"),
        # Formulários do site (leads e inscrições, POST /api/v1/public/leads/): por IP.
        "public_forms": config("THROTTLE_RATE_PUBLIC_FORMS", default="20/hour"),
        # E-mail de teste dos modelos de mensagem (logado): por usuário.
        "message_test": config("THROTTLE_RATE_MESSAGE_TEST", default="20/hour"),
    },
}

# Cadastro pelo site (tela de login → "Criar conta", 7 dias grátis). Desligue para só o suporte criar contas.
PUBLIC_SIGNUP_ENABLED = config("PUBLIC_SIGNUP_ENABLED", default=True, cast=bool)

SIMPLE_JWT = {
    # Curto (S-12): token roubado vale pouco. Web, desktop e app renovam sozinhos pelo refresh (7 dias, girado).
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=config("JWT_ACCESS_MINUTES", default=30, cast=int)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
}
JWT_AUTH_COOKIE = "srp_access"
JWT_AUTH_REFRESH_COOKIE = "srp_refresh"
AUTH_COOKIE_SECURE = not DEBUG
AUTH_COOKIE_SAMESITE = "Lax"

SPECTACULAR_SETTINGS = {
    "TITLE": "Starrp API",
    "DESCRIPTION": "ERP de varejo: PDV desktop/móvel, estoque, fiscal e financeiro.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

CORS_ALLOWED_ORIGINS = config("DJANGO_CORS_ALLOWED_ORIGINS", default="http://localhost:5173", cast=Csv())
CORS_ALLOW_CREDENTIALS = True
# As rotas do site (planos e formulários) têm o CORS delas: os domínios de cada chave pública, cadastrados no admin.
CORS_URLS_REGEX = r"^(?!/api/v1/public/(plans|leads)/).*$"
CORS_ALLOW_HEADERS = (*default_headers, "idempotency-key", "x-terminal-id", "x-store-id", "x-account-id",
                      "x-auth-transport")
# O Admin pode ser aberto por uma origem diferente da SPA (por exemplo, a
# porta 8000 em um Dev Tunnel). Não acople as origens confiáveis do CSRF às
# origens de CORS: CORS protege a API no navegador, enquanto CSRF também
# valida formulários HTML do Django Admin.
CSRF_TRUSTED_ORIGINS = config(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    default=",".join(CORS_ALLOWED_ORIGINS),
    cast=Csv(),
)
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_PATH = "/admin/"
# Nomes próprios (não `sessionid`/`csrftoken`): outro sistema no domínio pai (Domain=.star.dev.br, Path=/) manda um
# `sessionid` junto, o Django fica com o último cookie de mesmo nome e o login do admin "não pegava" (voltava ao login).
SESSION_COOKIE_NAME = "srp_admin_session"
CSRF_COOKIE_NAME = "srp_csrftoken"

# Login pelo usuário ou pelo e-mail (único). Ver starrp/core/authentication.py.
AUTHENTICATION_BACKENDS = ["starrp.core.authentication.UsernameOrEmailBackend"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Reutiliza a identidade oficial do frontend no admin (logos e favicons),
# evitando manter duas cópias da marca em lugares diferentes.
# No Docker o Dockerfile copia frontend/public para /frontend/public (= BASE_DIR.parent no container).
_FRONTEND_PUBLIC = BASE_DIR.parent / "frontend" / "public"
STATICFILES_DIRS = [_FRONTEND_PUBLIC] if _FRONTEND_PUBLIC.is_dir() else []
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
# Arquivos que NUNCA são servidos por URL (certificado A1, cifrado): fora do MEDIA_ROOT (core/secrets.py).
PRIVATE_MEDIA_ROOT = Path(config("PRIVATE_MEDIA_ROOT", default=str(BASE_DIR / "private")))
# Chave dos segredos cifrados no banco (CSC, senha do A1, tokens de integração). Gere com
#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Várias separadas por vírgula = rotação (a 1ª cifra, todas decifram). Sem ela (só desenvolvimento): deriva do
# SECRET_KEY. Perdeu a chave = perdeu os segredos: guarde junto do backup do banco.
FIELD_ENCRYPTION_KEY = config("FIELD_ENCRYPTION_KEY", default="")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
IMAGE_UPLOAD_MAX_BYTES = config("IMAGE_UPLOAD_MAX_BYTES", default=8 * 1024 * 1024, cast=int)

# Fiscal: Comunicador Fiscal ACBr em NUVEM (Docker, ACBR_MODO=nuvem — app-fiscal-acbr), que só o
# backend chama (PDV web e cancelamentos). O PDV desktop usa o Comunicador Fiscal desktop do caixa.
ACBRLIB_URL = config("ACBRLIB_URL", default="").rstrip("/")
ACBRLIB_TOKEN = config("ACBRLIB_TOKEN", default="")
ACBR_E2E_KEY = config("ACBR_E2E_KEY", default="")
# A API pede 60 s ou mais: menos que isso, desistimos de uma nota que ainda pode sair.
ACBRLIB_TIMEOUT = config("ACBRLIB_TIMEOUT", default=60, cast=int)

# Sincronização: papel desta instalação (vazio = desligada).
SYNC_NODE_TYPE = config("SYNC_NODE_TYPE", default="")  # "LOCAL" | "CLOUD"
SYNC_ENVIRONMENT = config("SYNC_ENVIRONMENT", default="development")

# Cosmos (assistente de IA): OpenAI pela API. Sem a chave, o widget avisa que está desligada.
OPENAI_API_KEY = config("OPENAI_API_KEY", default="")
OPENAI_BASE_URL = config("OPENAI_BASE_URL", default="") or None
OPENAI_MODEL = config("OPENAI_MODEL", default="") or "gpt-5.4-mini"  # vazio no .env também vale o padrão
OPENAI_TRANSCRIBE_MODEL = config("OPENAI_TRANSCRIBE_MODEL", default="gpt-4o-mini-transcribe")
OPENAI_TIMEOUT = config("OPENAI_TIMEOUT", default=90, cast=int)
# Roteamento por custo (services/cosmos/router.py): turno simples (saudação, comentar o resultado de uma
# confirmação, resumir o histórico) vai ao modelo leve; planilha/lote vai ao forte (vazio = OPENAI_MODEL).
OPENAI_MODEL_LIGHT = config("OPENAI_MODEL_LIGHT", default="gpt-5.4-nano")
OPENAI_MODEL_HEAVY = config("OPENAI_MODEL_HEAVY", default="")
# Modelos de raciocínio (gpt-5.x, o-series): none | low | medium | high. "low" = mais rápido e barato. Com
# ferramentas, os gpt-5.1+ vão sempre em "none" (exigência da API de chat): router.options.
OPENAI_REASONING_EFFORT = config("OPENAI_REASONING_EFFORT", default="low")
# Voltas modelo ⇄ ferramentas por mensagem (cada consulta à API é uma volta).
COSMOS_MAX_STEPS = config("COSMOS_MAX_STEPS", default=12, cast=int)
# Mensagens por minuto de um mesmo usuário. 0 = sem limite (padrão: usuário logado não tem limite).
COSMOS_MESSAGES_PER_MINUTE = config("COSMOS_MESSAGES_PER_MINUTE", default=0, cast=int)
# Teto de saída por chamada (inclui o raciocínio). O modelo leve usa um terço.
COSMOS_MAX_OUTPUT_TOKENS = config("COSMOS_MAX_OUTPUT_TOKENS", default=4000, cast=int)
# Janela do histórico: as últimas N falas do usuário vão inteiras; o que é mais antigo vira um resumo curto.
COSMOS_HISTORY_TURNS = config("COSMOS_HISTORY_TURNS", default=8, cast=int)

# Precificação (preço comparado com o mercado): chaves da PLATAFORMA das fontes com cadastro.
# Vazio = a fonte fica indisponível; pesquisa da equipe e Open Prices não precisam de chave.
# Teto de consultas por dia, somando todas as contas (o plano gratuito da SerpApi tem 250 por mês).
SERPAPI_KEY = config("SERPAPI_KEY", default="")
BLUESOFT_COSMOS_TOKEN = config("BLUESOFT_COSMOS_TOKEN", default="")
# Ferramenta própria de busca no Google Shopping (projeto search-shop): a fonte precisa dos dois.
SHOPPING_SEARCH_URL = config("SHOPPING_SEARCH_URL", default="")
SHOPPING_SEARCH_TOKEN = config("SHOPPING_SEARCH_TOKEN", default="")
# SERP API da Bright Data: a chave e o nome da zona. A conta pode ter os dela (admin do Django).
BRIGHTDATA_API_KEY = config("BRIGHTDATA_API_KEY", default="")
BRIGHTDATA_ZONE = config("BRIGHTDATA_ZONE", default="")
PRICE_DAILY_LIMITS = {"serpapi": config("PRICE_SERPAPI_DAILY", default=8, cast=int),
                      "google_shopping": config("PRICE_SHOPPING_SEARCH_DAILY", default=500, cast=int),
                      "brightdata": config("PRICE_BRIGHTDATA_DAILY", default=100, cast=int),
                      "cosmos": config("PRICE_COSMOS_DAILY", default=20, cast=int)}
# Analítico de SEO: volume de busca pelo Google Ads (KeywordPlanIdeaService). A conta pode ter as dela (admin do Django).
GOOGLE_ADS_API_VERSION = config("GOOGLE_ADS_API_VERSION", default="v26")
GOOGLE_ADS_CLIENT_ID = config("GOOGLE_ADS_CLIENT_ID", default="")
GOOGLE_ADS_CLIENT_SECRET = config("GOOGLE_ADS_CLIENT_SECRET", default="")
GOOGLE_ADS_REFRESH_TOKEN = config("GOOGLE_ADS_REFRESH_TOKEN", default="")
GOOGLE_ADS_CUSTOMER_ID = config("GOOGLE_ADS_CUSTOMER_ID", default="")
GOOGLE_ADS_LOGIN_CUSTOMER_ID = config("GOOGLE_ADS_LOGIN_CUSTOMER_ID", default="")
GOOGLE_ADS_DEVELOPER_TOKEN = config("GOOGLE_ADS_DEVELOPER_TOKEN", default="")  # só projeto antigo: descontinuado em 09/2026
PRICE_TRACKING_BATCH = config("PRICE_TRACKING_BATCH", default=200, cast=int)

# E-mail (redefinição de senha): com EMAIL_HOST envia por SMTP; sem ele, em desenvolvimento, sai no terminal.
EMAIL_HOST = config("EMAIL_HOST", default="")
EMAIL_PORT = config("EMAIL_PORT", default=587, cast=int)
EMAIL_HOST_USER = config("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = config("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_SSL = config("EMAIL_USE_SSL", default=EMAIL_PORT == 465, cast=bool)
EMAIL_USE_TLS = config("EMAIL_USE_TLS", default=not EMAIL_USE_SSL, cast=bool)
EMAIL_TIMEOUT = config("EMAIL_TIMEOUT", default=20, cast=int)
EMAIL_BACKEND = config("DJANGO_EMAIL_BACKEND", default=(
    f"django.core.mail.backends.{'smtp' if EMAIL_HOST else 'console'}.EmailBackend"))
DEFAULT_FROM_EMAIL = config("DJANGO_DEFAULT_FROM_EMAIL", default="Starrp <no-reply@localhost>")
# SMTP da CONTA (Integrações → E-mail (SMTP)): cobranças e avisos ao cliente. Os testes trocam por memória.
ACCOUNT_EMAIL_BACKEND = config("ACCOUNT_EMAIL_BACKEND", default="django.core.mail.backends.smtp.EmailBackend")
PASSWORD_RESET_TIMEOUT_MINUTES = 30

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": config("LOG_LEVEL", default="INFO")},
    # O Django já tem um handler de console no logger "django"; sem isto cada linha (ex.: o acesso
    # HTTP do runserver/Daphne) saía duas vezes — a dele e a da raiz.
    "loggers": {"django": {"handlers": ["console"], "level": config("LOG_LEVEL", default="INFO"),
                           "propagate": False}},
}
