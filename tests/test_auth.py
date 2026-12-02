import pytest

from app.config import get_settings
from app.security import is_valid_api_key


def test_constant_time_compare():
    assert is_valid_api_key("abc", "abc")
    assert not is_valid_api_key("abd", "abc")
    assert not is_valid_api_key(None, "abc")
    assert not is_valid_api_key("abc", "")


def test_protected_route_requires_key(client):
    r = client.post("/llm/complete", json={"prompt": "hi"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_protected_route_rejects_wrong_key(client):
    r = client.post("/llm/complete", json={"prompt": "hi"}, headers={"X-API-Key": "nope"})
    assert r.status_code == 401


def test_protected_route_accepts_key(client, auth):
    r = client.post("/llm/complete", json={"prompt": "hi"}, headers=auth)
    assert r.status_code == 200


def test_health_is_public(client):
    assert client.get("/health").status_code == 200


@pytest.fixture
def no_key(monkeypatch):
    def _set(env: str):
        monkeypatch.setenv("APP_API_KEY", "")
        monkeypatch.setenv("APP_ENV", env)
        get_settings.cache_clear()

    yield _set
    monkeypatch.undo()
    get_settings.cache_clear()


def test_empty_key_is_open_in_dev(client, no_key):
    no_key("dev")
    assert client.post("/llm/complete", json={"prompt": "hi"}).status_code == 200


def test_empty_key_is_closed_in_prod(client, no_key):
    no_key("prod")
    r = client.post("/llm/complete", json={"prompt": "hi"})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "auth_not_configured"
