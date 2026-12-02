"""OpenAI provider, using the official `openai` SDK and the Responses API.

Structured output uses the Responses API's native JSON-schema mode:
`text={"format": {"type": "json_schema", "name": ..., "schema": ..., "strict": True}}`.
"""

from app.llm.client import LLMError, LLMResult, split_system


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str, timeout: float):
        if not api_key:
            raise LLMError("llm_not_configured", "OPENAI_API_KEY is not set.", 503)
        import openai  # import tardio: só é necessário se este provider for o escolhido

        self._sdk = openai
        # Os retries ficam no LLMClient, por isso os do próprio SDK estão desligados.
        self.client = openai.OpenAI(api_key=api_key, timeout=timeout, max_retries=0)

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        model: str,
        max_tokens: int,
        json_schema: dict | None = None,
    ) -> LLMResult:
        system, chat = split_system(messages)
        kwargs: dict = {"model": model, "input": chat, "max_output_tokens": max_tokens}
        if system:
            kwargs["instructions"] = system
        if json_schema is not None:
            kwargs["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": "output",
                    "schema": json_schema,
                    "strict": True,
                }
            }

        resp = self.client.responses.create(**kwargs)

        for item in resp.output:
            for part in getattr(item, "content", None) or []:
                if getattr(part, "type", None) == "refusal":
                    raise LLMError("llm_refusal", "The model declined this request.", 422)
        if resp.status == "incomplete" and json_schema is not None:
            raise LLMError("llm_truncated", "Output was incomplete (token limit or filter).")
        usage = resp.usage
        return LLMResult(
            resp.output_text,
            usage.input_tokens if usage else None,
            usage.output_tokens if usage else None,
        )

    def is_retryable(self, exc: Exception) -> bool:
        if isinstance(exc, self._sdk.APIConnectionError):  # inclui timeouts
            return True
        if isinstance(exc, self._sdk.APIStatusError):
            return exc.status_code == 429 or exc.status_code >= 500
        return False
