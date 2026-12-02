"""Provider adapters tested offline: the SDK client is replaced by a stub that records the
request, so we check the payload shape and response parsing without network calls."""

from types import SimpleNamespace

import httpx
import pytest

from app.llm.anthropic_provider import AnthropicProvider
from app.llm.client import LLMError
from app.llm.openai_provider import OpenAIProvider

MSGS = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}]
SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}}


class Recorder:
    def __init__(self, response):
        self.response = response
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return self.response


def test_anthropic_payload_and_parsing():
    p = AnthropicProvider("sk-test", timeout=5)
    resp = SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text='{"a": "x"}')],
        usage=SimpleNamespace(input_tokens=3, output_tokens=4),
    )
    p.client = SimpleNamespace(messages=Recorder(resp))
    out = p.generate(MSGS, model="m", max_tokens=100, json_schema=SCHEMA)
    sent = p.client.messages.kwargs
    assert sent["system"] == "be brief"
    assert sent["messages"] == [{"role": "user", "content": "hi"}]
    assert sent["output_config"] == {"format": {"type": "json_schema", "schema": SCHEMA}}
    assert (out.text, out.input_tokens, out.output_tokens) == ('{"a": "x"}', 3, 4)


def test_anthropic_refusal_raises():
    p = AnthropicProvider("sk-test", timeout=5)
    resp = SimpleNamespace(stop_reason="refusal", content=[], usage=None)
    p.client = SimpleNamespace(messages=Recorder(resp))
    with pytest.raises(LLMError) as exc:
        p.generate(MSGS, model="m", max_tokens=10)
    assert exc.value.code == "llm_refusal"


def test_openai_payload_and_parsing():
    p = OpenAIProvider("sk-test", timeout=5)
    resp = SimpleNamespace(
        output=[SimpleNamespace(type="message", content=[SimpleNamespace(type="output_text")])],
        output_text='{"a": "x"}',
        status="completed",
        usage=SimpleNamespace(input_tokens=5, output_tokens=6),
    )
    p.client = SimpleNamespace(responses=Recorder(resp))
    out = p.generate(MSGS, model="m", max_tokens=100, json_schema=SCHEMA)
    sent = p.client.responses.kwargs
    assert sent["instructions"] == "be brief"
    assert sent["text"]["format"]["type"] == "json_schema"
    assert sent["text"]["format"]["strict"] is True
    assert out.text == '{"a": "x"}' and out.output_tokens == 6


def _status_error(sdk, status: int):
    req = httpx.Request("POST", "https://example.invalid")
    resp = httpx.Response(status, request=req)
    return sdk.APIStatusError("err", response=resp, body=None)


@pytest.mark.parametrize("provider_cls", [AnthropicProvider, OpenAIProvider])
def test_retryable_classification(provider_cls):
    p = provider_cls("sk-test", timeout=5)
    assert p.is_retryable(_status_error(p._sdk, 429))
    assert p.is_retryable(_status_error(p._sdk, 503))
    assert not p.is_retryable(_status_error(p._sdk, 400))
    assert not p.is_retryable(ValueError("x"))


def test_missing_key_is_reported():
    with pytest.raises(LLMError) as exc:
        AnthropicProvider("", timeout=5)
    assert exc.value.status_code == 503
