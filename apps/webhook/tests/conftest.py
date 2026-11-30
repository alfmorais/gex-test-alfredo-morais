import os

import pytest

from src.settings import get_settings

TEST_ENV = {
    "DATABASE_HOST": "localhost",
    "DATABASE_USER": "root",
    "DATABASE_PASSWORD": "test",
    "DATABASE_NAME": "gex_test",
    "DATABASE_PORT": "3306",
    "RABBITMQ_HOST": "localhost",
    "RABBITMQ_PORT": "5672",
    "RABBITMQ_USER": "guest",
    "RABBITMQ_PASSWORD": "guest",
    "GRUMER_SECRET_KEY": "00" * 32,
    "GRUMMER_SECRET_KEY": "00" * 32,
    "WEBHOOK_SIGNATURE_ENFORCED": "false",
}

for key, value in TEST_ENV.items():
    os.environ.setdefault(key, value)


@pytest.fixture(autouse=True)
def _reset_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
