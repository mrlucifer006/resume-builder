"""Ollama local LLM provider and model management helpers."""

import json
import logging
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from resume_builder.llm.base import LLMClient, post_json

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "http://localhost:11434"
DEFAULT_MODEL = "qwen3.5:4b"


class OllamaClient(LLMClient):
    """Client for a local or remote Ollama server."""

    name = "ollama"

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        super().__init__()
        self.model = (model or "").strip() or DEFAULT_MODEL
        self.base_url = ((base_url or "").strip() or DEFAULT_BASE_URL).rstrip("/")

    def _request_text(self, prompt: str, system: str, timeout: int) -> str:
        url = f"{self.base_url}/api/generate"
        payload = {
            "model": self.model,
            "prompt": prompt,
            "system": system,
            "format": "json",
            "stream": False,
            "think": False,
            "options": {
                "temperature": 0.2,
                "num_ctx": 8192,
            },
        }
        data = post_json(url, payload, timeout=timeout)
        response = data.get("response", "")
        if not isinstance(response, str):
            raise ValueError("Ollama response missing string 'response' field")
        return response


def list_models(base_url: str = DEFAULT_BASE_URL, timeout: float = 5.0) -> List[str]:
    """Return installed Ollama model names from GET /api/tags, or [] on failure."""
    base = ((base_url or "").strip() or DEFAULT_BASE_URL).rstrip("/")
    url = f"{base}/api/tags"
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return []
            data = json.loads(resp.read().decode("utf-8"))
        models = data.get("models", [])
        if not isinstance(models, list):
            return []
        names: List[str] = []
        for entry in models:
            if isinstance(entry, dict):
                name = str(entry.get("name") or entry.get("model") or "").strip()
                if name:
                    names.append(name)
        return names
    except Exception as exc:
        logger.debug("Ollama list_models failed: %s", exc)
        return []


def pull(
    base_url: str,
    model: str,
    on_progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    timeout: int = 600,
) -> bool:
    """Pull an Ollama model via streaming NDJSON POST /api/pull."""
    base = ((base_url or "").strip() or DEFAULT_BASE_URL).rstrip("/")
    target = (model or "").strip()
    if not target:
        return False

    url = f"{base}/api/pull"
    payload = {"name": target, "model": target, "stream": True}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                event = json.loads(line)
                if not isinstance(event, dict):
                    continue
                if on_progress is not None:
                    on_progress(event)
                if event.get("error"):
                    logger.warning("Ollama pull error for %s: %s", target, event.get("error"))
                    return False
        return True
    except Exception as exc:
        logger.warning("Ollama pull failed for %s: %s", target, exc)
        return False
