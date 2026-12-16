from config.settings.base import *  # noqa: F401,F403

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
CELERY_TASK_ALWAYS_EAGER = True
# Tarefas da Cosmos andam na hora (sem thread nem fila), para o teste ver o resultado.
COSMOS_TASKS_SYNC = True
PRICE_READ_IN_THREAD = False
REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_CLASSES": ()}  # noqa: F405
SECRET_KEY = "test-secret-key-with-at-least-32-bytes-of-entropy"
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
ACCOUNT_EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
