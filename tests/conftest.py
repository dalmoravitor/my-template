"""Shared fixtures. Env vars are set *before* the app is imported, because settings and
the DB engine are created at import time."""

import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="app-tests-"))
os.environ.update(
    {
        "APP_ENV": "test",
        "APP_API_KEY": "test-key",
        # Defina TEST_DATABASE_URL para rodar a suíte contra Postgres (ex.: o db do compose).
        "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_TMP / 'test.db'}"),
        "LLM_PROVIDER": "mock",
        "LLM_MODEL": "mock",
        "TELEGRAM_BOT_TOKEN": "",
        "CORS_ORIGINS": "",
        "MAX_UPLOAD_MB": "1",
    }
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402

API_KEY = "test-key"


@pytest.fixture(scope="session", autouse=True)
def _create_tables():
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture
def client():
    # O bloco `with` executa o lifespan da app (startup/shutdown).
    with TestClient(app) as c:
        yield c


@pytest.fixture
def auth():
    return {"X-API-Key": API_KEY}


@pytest.fixture
def settings():
    return get_settings()
