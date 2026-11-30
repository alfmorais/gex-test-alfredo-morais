import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from src.lifespan import lifespan
from src.settings import Settings, get_settings

VALID_KEY = "AA" * 32


def test_secret_key_is_normalized_to_lowercase():
    settings = Settings(GRUMER_SECRET_KEY=VALID_KEY)

    assert settings.GRUMER_SECRET_KEY == "aa" * 32


def test_accepts_specification_spelling():
    settings = Settings(GRUMMER_SECRET_KEY=VALID_KEY)

    assert settings.GRUMER_SECRET_KEY == "aa" * 32


def test_max_body_bytes_default(monkeypatch):
    monkeypatch.delenv("MAX_BODY_BYTES", raising=False)

    settings = Settings()

    assert settings.MAX_BODY_BYTES == 262144


def test_module_level_settings_alias_is_lazy(monkeypatch):
    monkeypatch.setattr("src.settings.settings.MAX_BODY_BYTES", 10)

    assert get_settings().MAX_BODY_BYTES == 10


@pytest.mark.parametrize("invalid_key", ["ab" * 31, "zz" * 32])
def test_invalid_secret_key_prevents_settings_creation(invalid_key):
    with pytest.raises(ValidationError, match="64 hex chars"):
        Settings(GRUMER_SECRET_KEY=invalid_key)


def test_invalid_secret_key_prevents_cached_settings(monkeypatch):
    monkeypatch.setenv("GRUMER_SECRET_KEY", "ab" * 31)
    monkeypatch.setenv("GRUMMER_SECRET_KEY", "ab" * 31)
    get_settings.cache_clear()

    with pytest.raises(ValidationError, match="64 hex chars"):
        get_settings()


@pytest.mark.asyncio
async def test_invalid_secret_key_prevents_startup(monkeypatch):
    monkeypatch.setenv("GRUMER_SECRET_KEY", "ab" * 31)
    monkeypatch.setenv("GRUMMER_SECRET_KEY", "ab" * 31)
    get_settings.cache_clear()

    app = FastAPI(lifespan=lifespan)

    with pytest.raises(ValidationError, match="64 hex chars"):
        async with lifespan(app):
            pass
