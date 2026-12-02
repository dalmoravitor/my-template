"""Provider-agnostic LLM client.

Usage:
    llm = get_llm_client()
    result = llm.complete("Summarize: ...")                 # -> LLMResult
    obj = llm.extract(messages, MyPydanticModel)            # -> MyPydanticModel
    data = llm.extract_json(messages, {"type": "object", ...})  # -> dict

What this layer adds on top of the provider SDKs:
- one interface for Anthropic, OpenAI and a deterministic mock (`LLM_PROVIDER`);
- retries with exponential backoff on 429/5xx/connection errors;
- structured output via each provider's native JSON-schema mode, validated locally,
  re-asking the model up to `VALIDATION_RETRIES` times if validation fails;
- one `llm_calls` row per request (hash of the prompt only; never the prompt or keys).
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import get_settings
from app.errors import AppError

logger = logging.getLogger(__name__)

VALIDATION_RETRIES = 2
T = TypeVar("T", bound=BaseModel)
Messages = str | list[dict[str, str]]


class LLMError(AppError):
    def __init__(self, code: str, message: str, status_code: int = 502):
        super().__init__(code, message, status_code)


@dataclass
class LLMResult:
    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class Provider(Protocol):
    """What a provider must implement. See anthropic_provider.py for an example."""

    name: str

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        model: str,
        max_tokens: int,
        json_schema: dict | None = None,
    ) -> LLMResult: ...

    def is_retryable(self, exc: Exception) -> bool: ...


# ---------- helpers ----------


def normalize_messages(messages: Messages, system: str | None = None) -> list[dict[str, str]]:
    """Accept a plain string or a list of {"role", "content"} dicts."""
    msgs = [{"role": "user", "content": messages}] if isinstance(messages, str) else list(messages)
    if system:
        msgs = [{"role": "system", "content": system}, *msgs]
    return msgs


def split_system(messages: list[dict[str, str]]) -> tuple[str | None, list[dict[str, str]]]:
    """Separate system messages (both SDKs take them as a separate parameter)."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    chat = [m for m in messages if m["role"] != "system"]
    return system or None, chat


def prompt_hash(messages: list[dict[str, str]]) -> str:
    return hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()


def to_strict_schema(schema: dict) -> dict:
    """Make a JSON Schema compatible with the providers' strict structured-output mode:
    every object gets `additionalProperties: false` and lists all its properties as
    `required`. Optional Pydantic fields are typed `X | None`, so the model can still
    answer `null` for them."""
    schema = copy.deepcopy(schema)

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" or "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node.get("properties", {}).keys())
            node.pop("default", None)  # não suportado no modo strict
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(schema)
    return schema


# ---------- client ----------


class LLMClient:
    def __init__(
        self,
        provider: Provider,
        model: str,
        *,
        max_retries: int = 3,
        max_tokens: int = 16000,
        log_calls: bool = True,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.provider = provider
        self.model = model
        self.max_retries = max_retries
        self.max_tokens = max_tokens
        self.log_calls = log_calls
        self._sleep = sleep

    # -- API pública --

    def complete(
        self, messages: Messages, *, system: str | None = None, max_tokens: int | None = None
    ) -> LLMResult:
        msgs = normalize_messages(messages, system)
        return self._call("complete", msgs, max_tokens=max_tokens)

    def extract(self, messages: Messages, schema: type[T], *, system: str | None = None) -> T:
        """Return an instance of `schema` (a Pydantic model), validated."""
        json_schema = to_strict_schema(schema.model_json_schema())
        return self._extract_loop(
            normalize_messages(messages, system), json_schema, schema.model_validate_json
        )

    def extract_json(
        self, messages: Messages, json_schema: dict, *, system: str | None = None
    ) -> dict:
        """Same as `extract`, for an arbitrary JSON Schema (validated with `jsonschema`)."""
        import jsonschema  # faz parte do extra `llm`

        jsonschema.Draft202012Validator.check_schema(json_schema)
        validator = jsonschema.Draft202012Validator(json_schema)

        def validate(raw: str) -> dict:
            data = json.loads(raw)
            errors = sorted(validator.iter_errors(data), key=lambda e: list(e.path))
            if errors:
                raise ValueError("; ".join(e.message for e in errors[:5]))
            return data

        strict = to_strict_schema(json_schema)
        return self._extract_loop(normalize_messages(messages, system), strict, validate)

    # -- internos --

    def _extract_loop(self, msgs: list[dict[str, str]], json_schema: dict, parse: Callable):
        for attempt in range(VALIDATION_RETRIES + 1):
            result = self._call("extract", msgs, json_schema=json_schema)
            try:
                return parse(result.text)
            except (ValidationError, ValueError) as exc:  # JSONDecodeError é um ValueError
                logger.warning("LLM output failed validation (attempt %d): %s", attempt + 1, exc)
                # Mostra ao modelo a própria resposta e o erro, e pede de novo.
                msgs = [
                    *msgs,
                    {"role": "assistant", "content": result.text},
                    {
                        "role": "user",
                        "content": "That output did not match the schema: "
                        f"{str(exc)[:1000]}\nReturn only corrected JSON.",
                    },
                ]
        raise LLMError("llm_invalid_output", "The model did not return valid structured output.")

    def _call(
        self,
        operation: str,
        msgs: list[dict[str, str]],
        *,
        json_schema: dict | None = None,
        max_tokens: int | None = None,
    ) -> LLMResult:
        start = time.perf_counter()
        result: LLMResult | None = None
        error: str | None = None
        try:
            result = self._with_retries(
                lambda: self.provider.generate(
                    msgs,
                    model=self.model,
                    max_tokens=max_tokens or self.max_tokens,
                    json_schema=json_schema,
                )
            )
            return result
        except LLMError as exc:
            error = f"{exc.code}: {exc.message}"
            raise
        except Exception as exc:
            error = f"{type(exc).__name__}: {str(exc)[:300]}"
            logger.warning("LLM provider error: %s", error)
            raise LLMError("llm_provider_error", "The LLM provider returned an error.") from exc
        finally:
            self._record(operation, msgs, start, result, error)

    def _with_retries(self, fn: Callable[[], LLMResult]) -> LLMResult:
        for attempt in range(self.max_retries + 1):
            try:
                return fn()
            except Exception as exc:
                if attempt >= self.max_retries or not self.provider.is_retryable(exc):
                    raise
                delay = min(2**attempt, 30) + random.uniform(0, 0.5)
                logger.info(
                    "Retryable LLM error (%s); retrying in %.1fs", type(exc).__name__, delay
                )
                self._sleep(delay)
        raise AssertionError("unreachable")

    def _record(self, operation, msgs, start, result: LLMResult | None, error: str | None) -> None:
        if not self.log_calls:
            return
        from app.db import SessionLocal
        from app.models import LLMCall

        try:
            with SessionLocal() as db:
                db.add(
                    LLMCall(
                        provider=self.provider.name,
                        model=self.model,
                        operation=operation,
                        input_tokens=result.input_tokens if result else None,
                        output_tokens=result.output_tokens if result else None,
                        latency_ms=round((time.perf_counter() - start) * 1000, 1),
                        success=error is None,
                        error=error,
                        prompt_hash=prompt_hash(msgs),
                    )
                )
                db.commit()
        except Exception:
            # O registro nunca pode quebrar a requisição em si.
            logger.exception("Could not record LLM call")


# ---------- factory ----------


def build_provider(name: str) -> Provider:
    settings = get_settings()
    if name == "mock":
        from app.llm.mock_provider import MockProvider

        return MockProvider()
    if name == "anthropic":
        from app.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider(settings.anthropic_api_key, settings.llm_timeout_seconds)
    if name == "openai":
        from app.llm.openai_provider import OpenAIProvider

        return OpenAIProvider(settings.openai_api_key, settings.llm_timeout_seconds)
    raise LLMError("llm_not_configured", f"Unknown LLM_PROVIDER '{name}'.", 503)


@lru_cache
def get_llm_client() -> LLMClient:
    """Shared client built from settings. Also usable as a FastAPI dependency, which lets
    tests swap it with `app.dependency_overrides[get_llm_client] = ...`."""
    settings = get_settings()
    return LLMClient(
        build_provider(settings.llm_provider),
        settings.llm_model,
        max_retries=settings.llm_max_retries,
        max_tokens=settings.llm_max_tokens,
    )
