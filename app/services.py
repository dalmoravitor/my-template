"""Use-case functions shared by the HTTP routes and the Telegram bot.

Routes stay thin (parse request -> call a service -> return response) and the bot calls
these same functions directly, without internal HTTP requests.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.errors import AppError
from app.llm.client import LLMClient, LLMResult
from app.llm.registry import SCHEMAS

if TYPE_CHECKING:
    pass

EXTRACT_SYSTEM_PROMPT = (
    "You extract structured data from the user's text. Use only information present in "
    "the text; use null (or an empty list) when something is missing."
)

# ---------- LLM ----------


def complete_text(
    llm: LLMClient,
    prompt: str | None = None,
    messages: list[dict[str, str]] | None = None,
    system: str | None = None,
    max_tokens: int | None = None,
) -> LLMResult:
    if not prompt and not messages:
        raise AppError("bad_request", "Send either 'prompt' or 'messages'.", 422)
    return llm.complete(messages or prompt, system=system, max_tokens=max_tokens)


def extract_from_text(
    llm: LLMClient,
    text: str,
    schema_name: str | None = None,
    json_schema: dict | None = None,
    instructions: str | None = None,
) -> dict[str, Any]:
    if bool(schema_name) == bool(json_schema):
        raise AppError("bad_request", "Send exactly one of 'schema_name' or 'json_schema'.", 422)
    system = EXTRACT_SYSTEM_PROMPT + (f"\n\n{instructions}" if instructions else "")
    if schema_name:
        model = SCHEMAS.get(schema_name)
        if model is None:
            known = ", ".join(sorted(SCHEMAS))
            raise AppError("unknown_schema", f"Unknown schema '{schema_name}'. Known: {known}", 404)
        return llm.extract(text, model, system=system).model_dump(mode="json")

    import jsonschema

    try:
        return llm.extract_json(text, json_schema, system=system)
    except jsonschema.SchemaError as exc:
        raise AppError("invalid_json_schema", f"Invalid JSON Schema: {exc.message}", 422) from exc
