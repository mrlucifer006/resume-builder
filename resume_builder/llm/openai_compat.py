"""OpenAI-compatible chat completions provider (OpenAI, Groq, OpenRouter, custom)."""

from typing import Any, Dict, List

from resume_builder.llm.base import LLMClient, post_json


class OpenAICompatClient(LLMClient):
    """Client for OpenAI-compatible /chat/completions endpoints."""

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        name: str = "openai",
    ) -> None:
        super().__init__()
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip()
        self.base_url = (base_url or "").strip().rstrip("/")
        self.name = name

    def _request_text(self, prompt: str, system: str, timeout: int) -> str:
        if not self.base_url:
            raise ValueError(f"{self.name} base_url is required")
        if not self.model:
            raise ValueError(f"{self.name} model is required")

        url = f"{self.base_url}/chat/completions"
        messages: List[Dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }
        headers: Dict[str, str] = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        data = post_json(url, payload, headers=headers, timeout=timeout)
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ValueError(f"{self.name} response missing choices")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise ValueError(f"{self.name} response missing message content")
        return message["content"]
