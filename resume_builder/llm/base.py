"""Base LLM client interface and shared HTTP/JSON helpers."""

import json
import logging
import re
import threading
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)


def _clean_json_response(raw_text: str) -> str:
    """Strip <think> tags, markdown code blocks, and leading/trailing whitespace."""
    text = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL)
    text = text.strip()

    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        text = match.group(1).strip()

    return text


def _sanitize_error(msg: str) -> str:
    """Redact query-string API keys if present in exception messages."""
    return re.sub(r"([?&]key=)[^&\s\"']+", r"\1***", msg)


def post_json(
    url: str,
    payload: Dict[str, Any],
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 180,
) -> Dict[str, Any]:
    """POST a JSON payload using stdlib urllib and return the parsed JSON object."""
    req_headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=req_headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status < 200 or resp.status >= 300:
            raise urllib.error.HTTPError(url, resp.status, resp.reason, resp.headers, None)
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object from API, got {type(data).__name__}")
    return data


class LLMClient:
    """Abstract base class for pluggable JSON-generating LLM clients."""

    name: str = "base"

    def __init__(self) -> None:
        self._error_state = threading.local()

    def _set_last_error(self, msg: Optional[str]) -> None:
        self._error_state.last_error = msg

    def _get_last_error(self) -> Optional[str]:
        return getattr(self._error_state, "last_error", None)

    def _request_text(self, prompt: str, system: str, timeout: int) -> str:
        raise NotImplementedError

    def generate_json(
        self,
        prompt: str,
        system: str,
        timeout: int = 180,
    ) -> Optional[Dict[str, Any]]:
        """Generate a JSON object response; never raises and returns None on failure."""
        self._set_last_error(None)
        try:
            raw_text = self._request_text(prompt, system, timeout)
            if not isinstance(raw_text, str) or not raw_text.strip():
                self._set_last_error(f"{self.name} returned an empty response")
                logger.warning("%s returned an empty response", self.name)
                return None
            cleaned = _clean_json_response(raw_text)
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                return parsed
            err = f"{self.name} response parsed to non-dict: {type(parsed).__name__}"
            self._set_last_error(err)
            logger.warning(err)
            return None
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace").strip()
            except Exception:
                pass
            finally:
                try:
                    exc.close()
                except Exception:
                    pass
            detail = _sanitize_error(f"HTTP {exc.code}: {exc.reason}")
            if body:
                detail = f"{detail} ({_sanitize_error(body[:200])})"
            self._set_last_error(detail)
            logger.warning("%s generate_json failed: %s", self.name, detail)
            return None
        except Exception as exc:
            detail = _sanitize_error(str(exc) or type(exc).__name__)
            self._set_last_error(detail)
            logger.warning("%s generate_json failed: %s", self.name, detail)
            return None

    def check(self) -> Tuple[bool, str]:
        """Verify provider connectivity with a tiny JSON generation call."""
        result = self.generate_json(
            prompt='Return JSON: {"ok": true}',
            system='Respond only with valid JSON: {"ok": true}',
            timeout=15,
        )
        if result is not None:
            return True, f"{self.name} OK"
        return False, self._get_last_error() or f"{self.name} check failed"
