"""Google Gemini API provider."""

import urllib.parse
from typing import Any, Dict

from resume_builder.llm.base import LLMClient, post_json

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com"
DEFAULT_MODEL = "gemini-2.5-flash"


class GeminiClient(LLMClient):
    """Client for Google Gemini generateContent endpoint."""

    name = "gemini"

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
        model_seg = urllib.parse.quote(self.model, safe="")
        key_q = urllib.parse.quote(self.api_key, safe="")
        url = f"{self.base_url}/v1beta/models/{model_seg}:generateContent?key={key_q}"

        payload: Dict[str, Any] = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.2,
            },
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        data = post_json(url, payload, timeout=timeout)
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise ValueError("Gemini response missing candidates")
        cand = candidates[0] if isinstance(candidates[0], dict) else {}
        content = cand.get("content") if isinstance(cand.get("content"), dict) else {}
        parts = content.get("parts")
        if not isinstance(parts, list) or not parts:
            raise ValueError("Gemini response missing content parts")
        for part in parts:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                return part["text"]
        raise ValueError("Gemini response parts missing text")
