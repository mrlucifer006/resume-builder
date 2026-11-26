"""Anthropic Messages API provider."""

from typing import Any, Dict

from resume_builder.llm.base import LLMClient, post_json

DEFAULT_BASE_URL = "https://api.anthropic.com"
DEFAULT_MODEL = "claude-haiku-4-5"
ANTHROPIC_VERSION = "2023-06-01"


class AnthropicClient(LLMClient):
    """Client for Anthropic /v1/messages endpoint."""

    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        super().__init__()
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip() or DEFAULT_MODEL
        self.base_url = ((base_url or "").strip() or DEFAULT_BASE_URL).rstrip("/")

    def _request_text(self, prompt: str, system: str, timeout: int) -> str:
        url = (
            f"{self.base_url}/messages"
            if self.base_url.endswith("/v1")
            else f"{self.base_url}/v1/messages"
        )
        payload: Dict[str, Any] = {
            "model": self.model,
            "max_tokens": 4096,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            payload["system"] = system

        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": ANTHROPIC_VERSION,
        }
        data = post_json(url, payload, headers=headers, timeout=timeout)
        content = data.get("content")
        if not isinstance(content, list) or not content:
            raise ValueError("Anthropic response missing content")
        for block in content:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                return block["text"]
        raise ValueError("Anthropic response content missing text block")
