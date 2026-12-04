import os
import subprocess
import sys


def _database_engine(environment):
    process_env = {
        **os.environ,
        "DJANGO_ENV": environment,
        "POSTGRES_DB": "starrp",
        "API_URL": "https://starrp.example.com",
    }
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from config.settings.base import DATABASES; print(DATABASES['default']['ENGINE'])",
        ],
        check=True,
        capture_output=True,
        env=process_env,
        text=True,
    )
    return result.stdout.strip()


def test_development_always_uses_sqlite_even_with_postgres_credentials():
    assert _database_engine("development") == "django.db.backends.sqlite3"


def test_production_uses_postgres():
    assert _database_engine("production") == "django.db.backends.postgresql"
