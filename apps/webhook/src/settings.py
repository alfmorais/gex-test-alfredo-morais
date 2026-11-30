from functools import lru_cache

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SECRET_KEY_BYTES = 32
SECRET_KEY_HEX_LENGTH = SECRET_KEY_BYTES * 2
HEX_CHARS = frozenset("0123456789abcdefABCDEF")


class Settings(BaseSettings):
    DATABASE_HOST: str
    DATABASE_USER: str
    DATABASE_PASSWORD: str
    DATABASE_NAME: str
    DATABASE_PORT: int
    DATABASE_ECHO: bool = False
    DATABASE_FUTURE: bool = True
    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 5
    DATABASE_POOL_PRE_PING: bool = True
    DATABASE_POOL_RECYCLE: int = 180
    DATABASE_POOL_TIMEOUT: int = 30

    RABBITMQ_HOST: str
    RABBITMQ_PORT: int
    RABBITMQ_USER: str
    RABBITMQ_PASSWORD: str

    MAX_BODY_BYTES: int = 262144

    # The repository historically uses GRUMER_ (one "m"); accept the
    # GRUMMER_ spelling used by the specification as well.
    GRUMER_SECRET_KEY: str = Field(
        validation_alias=AliasChoices(
            "GRUMMER_SECRET_KEY",
            "GRUMER_SECRET_KEY",
        )
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )

    @field_validator("GRUMER_SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, value: str) -> str:
        if len(value) != SECRET_KEY_HEX_LENGTH or any(
            char not in HEX_CHARS for char in value
        ):
            raise ValueError(
                "GRUMER_SECRET_KEY must be 64 hex chars (32 bytes)"
            )
        return value.lower()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def __getattr__(name: str) -> Settings:
    # Compatibility with older tests/code that access ``settings`` as a
    # module attribute; the value is still resolved lazily and cached.
    if name == "settings":
        return get_settings()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
