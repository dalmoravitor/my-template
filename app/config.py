"""Application settings, read from environment variables (and an optional `.env` file).

`pydantic-settings` maps each field to an env var with the same name (case-insensitive),
so `app_api_key` is read from `APP_API_KEY`, `database_url` from `DATABASE_URL`, etc.
"""

from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SQLITE_FALLBACK_URL = "sqlite:///./local.db"


def normalize_database_url(url: str) -> str:
    """Return a SQLAlchemy URL that uses the psycopg 3 driver for Postgres.

    Hosting providers (Railway, Heroku, ...) usually hand out `postgres://` or
    `postgresql://` URLs. SQLAlchemy would pick psycopg2 for those, so we rewrite the
    scheme to `postgresql+psycopg://`. An empty value falls back to a local SQLite file,
    which is only meant for development and tests.
    """
    url = (url or "").strip()
    if not url:
        return SQLITE_FALLBACK_URL
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "app-template"
    app_env: Literal["dev", "test", "prod"] = "dev"
    app_api_key: str = ""
    log_level: str = "INFO"
    port: int = 8000

    database_url: str = ""

    # Lista separada por vírgula, ex.: "https://meuapp.com,http://localhost:3000". "*" libera tudo.
    cors_origins: str = ""
    max_upload_mb: int = 10

    llm_provider: Literal["anthropic", "openai", "mock"] = "mock"
    llm_model: str = "mock"
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 3
    llm_max_tokens: int = 16000
    anthropic_api_key: str = ""
    openai_api_key: str = ""

    # Limite de segurança: o treino é síncrono, então o tamanho do dataset é limitado.
    ml_max_train_rows: int = 200_000

    telegram_bot_token: str = ""
    # IDs de usuários do Telegram separados por vírgula. Vazio = qualquer pessoa pode usar o bot.
    telegram_allowed_ids: str = ""

    @field_validator("database_url")
    @classmethod
    def _normalize_db_url(cls, value: str) -> str:
        return normalize_database_url(value)

    @property
    def is_dev(self) -> bool:
        return self.app_env in ("dev", "test")

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def telegram_allowed_id_set(self) -> set[int]:
        return {int(x) for x in self.telegram_allowed_ids.split(",") if x.strip()}

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    """Cached settings instance. Tests can call `get_settings.cache_clear()` after
    changing env vars."""
    return Settings()
