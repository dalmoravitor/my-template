"""Deterministic provider for tests, local development and demos (no network, no key).

- `complete`: echoes the last user message.
- structured output: builds a placeholder object that satisfies the JSON Schema.
- `invalid_outputs=N`: the first N structured answers are broken JSON, to exercise the
  validation-retry path in tests.
"""

import json
from typing import Any

from app.llm.client import LLMResult


class MockProvider:
    name = "mock"

    def __init__(self, invalid_outputs: int = 0):
        self.invalid_outputs = invalid_outputs
        self.calls = 0

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        model: str,
        max_tokens: int,
        json_schema: dict | None = None,
    ) -> LLMResult:
        self.calls += 1
        last_user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        if json_schema is None:
            text = f"[mock] {last_user[:500]}"
        elif self.invalid_outputs > 0:
            self.invalid_outputs -= 1
            text = "{not valid json"
        else:
            text = json.dumps(example_from_schema(json_schema))
        return LLMResult(text, input_tokens=len(last_user.split()), output_tokens=len(text.split()))

    def is_retryable(self, exc: Exception) -> bool:
        return False


def example_from_schema(schema: dict, root: dict | None = None) -> Any:
    """Return a deterministic value that validates against a (simple) JSON Schema."""
    root = root or schema
    if "$ref" in schema:  # only local refs such as "#/$defs/Item"
        node: Any = root
        for part in schema["$ref"].lstrip("#/").split("/"):
            node = node[part]
        return example_from_schema(node, root)
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return schema["enum"][0]
    for key in ("anyOf", "oneOf", "allOf"):
        if key in schema:
            return example_from_schema(schema[key][0], root)

    kind = schema.get("type", "object")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")
    if kind == "object":
        props = schema.get("properties", {})
        return {name: example_from_schema(sub, root) for name, sub in props.items()}
    if kind == "array":
        n = schema.get("minItems", 1)
        return [example_from_schema(schema.get("items", {}), root) for _ in range(n)]
    if kind == "string":
        return "mock"
    if kind == "integer":
        return int(schema.get("minimum", 0))
    if kind == "number":
        return float(schema.get("minimum", 0))
    if kind == "boolean":
        return False
    return None
