import json

import pytest
from pydantic import BaseModel

from app.db import SessionLocal
from app.llm.client import LLMClient, LLMError, LLMResult, get_llm_client, to_strict_schema
from app.llm.mock_provider import MockProvider, example_from_schema
from app.main import app
from app.models import LLMCall


class Person(BaseModel):
    name: str
    age: int
    tags: list[str]
    nickname: str | None = None


def make_client(provider, **kw) -> LLMClient:
    return LLMClient(provider, "mock-model", sleep=lambda _: None, **kw)


def test_complete_is_deterministic():
    llm = make_client(MockProvider())
    assert llm.complete("hello").text == llm.complete("hello").text == "[mock] hello"


def test_extract_returns_validated_model():
    person = make_client(MockProvider()).extract("Ana, 30", Person)
    assert isinstance(person, Person)
    assert person.name == "mock"


def test_extract_retries_on_invalid_output():
    provider = MockProvider(invalid_outputs=2)
    person = make_client(provider).extract("Ana, 30", Person)
    assert isinstance(person, Person)
    assert provider.calls == 3  # 2 inválidas + 1 válida


def test_extract_gives_up_after_two_retries():
    provider = MockProvider(invalid_outputs=3)
    with pytest.raises(LLMError) as exc:
        make_client(provider).extract("Ana, 30", Person)
    assert exc.value.code == "llm_invalid_output"
    assert provider.calls == 3


def test_extract_json_with_raw_schema():
    schema = {
        "type": "object",
        "properties": {"city": {"type": "string"}, "pop": {"type": "integer"}},
        "required": ["city"],
    }
    data = make_client(MockProvider()).extract_json("Lisbon", schema)
    assert data == {"city": "mock", "pop": 0}


def test_strict_schema_marks_everything_required():
    strict = to_strict_schema(Person.model_json_schema())
    assert strict["additionalProperties"] is False
    assert set(strict["required"]) == {"name", "age", "tags", "nickname"}


def test_example_from_schema_resolves_refs():
    class Inner(BaseModel):
        x: int

    class Outer(BaseModel):
        inner: Inner

    assert example_from_schema(Outer.model_json_schema()) == {"inner": {"x": 0}}


class FlakyProvider:
    """Fails with a retryable error N times, then succeeds."""

    name = "flaky"

    def __init__(self, failures: int, retryable: bool = True):
        self.failures = failures
        self.retryable = retryable
        self.calls = 0

    def generate(self, messages, *, model, max_tokens, json_schema=None):
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError("HTTP 429")
        return LLMResult("ok", 1, 1)

    def is_retryable(self, exc):
        return self.retryable


def test_backoff_retries_retryable_errors():
    sleeps = []
    provider = FlakyProvider(failures=2)
    llm = LLMClient(provider, "m", max_retries=3, sleep=sleeps.append)
    assert llm.complete("x").text == "ok"
    assert provider.calls == 3
    assert len(sleeps) == 2 and sleeps[1] > sleeps[0]


def test_non_retryable_error_fails_fast():
    provider = FlakyProvider(failures=1, retryable=False)
    with pytest.raises(LLMError) as exc:
        make_client(provider).complete("x")
    assert exc.value.code == "llm_provider_error"
    assert provider.calls == 1


def test_each_call_is_logged_without_prompt():
    with SessionLocal() as db:
        before = db.query(LLMCall).count()
    make_client(MockProvider()).complete("secret prompt text")
    with SessionLocal() as db:
        rows = db.query(LLMCall).order_by(LLMCall.id.desc()).all()
        assert len(rows) == before + 1
        row = rows[0]
        assert row.success and row.provider == "mock" and len(row.prompt_hash) == 64
        assert "secret" not in json.dumps([row.prompt_hash, row.error])


def test_failed_call_is_logged():
    with pytest.raises(LLMError):
        make_client(FlakyProvider(1, retryable=False)).complete("x")
    with SessionLocal() as db:
        row = db.query(LLMCall).order_by(LLMCall.id.desc()).first()
        assert row.success is False and "RuntimeError" in row.error


# ---------- HTTP ----------


def test_complete_endpoint(client, auth):
    r = client.post("/llm/complete", json={"prompt": "ping"}, headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["text"] == "[mock] ping" and body["provider"] == "mock"


def test_complete_requires_prompt_or_messages(client, auth):
    r = client.post("/llm/complete", json={}, headers=auth)
    assert r.status_code == 422


def test_extract_endpoint_with_registered_schema(client, auth):
    r = client.post("/llm/extract", json={"text": "hello", "schema_name": "summary"}, headers=auth)
    assert r.status_code == 200
    assert set(r.json()["data"]) == {"title", "summary", "keywords", "language"}


def test_extract_endpoint_with_json_schema(client, auth):
    schema = {"type": "object", "properties": {"n": {"type": "number"}}}
    r = client.post("/llm/extract", json={"text": "x", "json_schema": schema}, headers=auth)
    assert r.status_code == 200
    assert r.json()["data"] == {"n": 0.0}


def test_extract_endpoint_rejects_invalid_schema(client, auth):
    r = client.post(
        "/llm/extract", json={"text": "x", "json_schema": {"type": "nope"}}, headers=auth
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_json_schema"


def test_extract_endpoint_unknown_schema(client, auth):
    r = client.post("/llm/extract", json={"text": "x", "schema_name": "zzz"}, headers=auth)
    assert r.status_code == 404


def test_extract_endpoint_validation_failure_returns_502(client, auth):
    app.dependency_overrides[get_llm_client] = lambda: make_client(MockProvider(invalid_outputs=5))
    try:
        r = client.post("/llm/extract", json={"text": "x", "schema_name": "summary"}, headers=auth)
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "llm_invalid_output"


def test_domain_example_route(client, auth):
    r = client.post("/example/contact", json={"text": "Ana <ana@x.io>"}, headers=auth)
    assert r.status_code == 200
    assert set(r.json()) == {"name", "email", "company"}
