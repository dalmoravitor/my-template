"""Anthropic (Claude) provider, using the official `anthropic` SDK.

Structured output uses the Messages API's native JSON-schema mode:
`output_config={"format": {"type": "json_schema", "schema": ...}}`.
"""

from app.llm.client import LLMError, LLMResult, split_system


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, timeout: float):
        if not api_key:
            raise LLMError("llm_not_configured", "ANTHROPIC_API_KEY is not set.", 503)
        import anthropic  # import tardio: só é necessário se este provider for o escolhido

        self._sdk = anthropic
        # Os retries ficam no LLMClient, por isso os do próprio SDK estão desligados.
        self.client = anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=0)

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        model: str,
        max_tokens: int,
        json_schema: dict | None = None,
    ) -> LLMResult:
        system, chat = split_system(messages)
        kwargs: dict = {"model": model, "max_tokens": max_tokens, "messages": chat}
        if system:
            kwargs["system"] = system
        if json_schema is not None:
            kwargs["output_config"] = {"format": {"type": "json_schema", "schema": json_schema}}

        resp = self.client.messages.create(**kwargs)

        if resp.stop_reason == "refusal":
            raise LLMError("llm_refusal", "The model declined this request.", 422)
        if resp.stop_reason == "max_tokens" and json_schema is not None:
            raise LLMError("llm_truncated", "Output hit LLM_MAX_TOKENS before completing.")
        text = "".join(block.text for block in resp.content if block.type == "text")
        return LLMResult(text, resp.usage.input_tokens, resp.usage.output_tokens)

    def is_retryable(self, exc: Exception) -> bool:
        if isinstance(exc, self._sdk.APIConnectionError):  # inclui timeouts
            return True
        if isinstance(exc, self._sdk.APIStatusError):
            return exc.status_code == 429 or exc.status_code >= 500
        return False
