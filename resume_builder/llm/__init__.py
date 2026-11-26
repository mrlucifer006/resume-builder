"""Pluggable LLM provider registry."""

from typing import Any, Dict, Optional

from resume_builder.llm.anthropic import AnthropicClient
from resume_builder.llm.base import LLMClient
from resume_builder.llm.gemini import GeminiClient
from resume_builder.llm.ollama import OllamaClient
from resume_builder.llm.openai_compat import OpenAICompatClient

PROVIDERS: Dict[str, Dict[str, str]] = {
    "ollama": {
        "label": "Ollama (local)",
        "base_url": "http://localhost:11434",
        "model": "qwen3.5:4b",
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4.1-mini",
    },
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
    },
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4.1-mini",
    },
    "custom": {
        "label": "Custom (OpenAI-compatible)",
        "base_url": "",
        "model": "",
    },
    "anthropic": {
        "label": "Anthropic",
        "base_url": "https://api.anthropic.com",
        "model": "claude-haiku-4-5",
    },
    "gemini": {
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com",
        "model": "gemini-2.5-flash",
    },
}

_OPENAI_COMPAT_PROVIDERS = {"openai", "groq", "openrouter", "custom"}


def get_client(llm_settings: Dict[str, Any]) -> Optional[LLMClient]:
    """Instantiate an LLMClient from settings['llm'], or None if provider is 'none'."""
    if not isinstance(llm_settings, dict):
        return None

    provider = str(llm_settings.get("provider") or "").strip().lower()
    if not provider or provider == "none":
        return None

    meta = PROVIDERS.get(provider)
    if meta is None:
        return None

    base_url = str(llm_settings.get("base_url") or "").strip() or meta["base_url"]
    model = str(llm_settings.get("model") or "").strip() or meta["model"]
    api_key = str(llm_settings.get("api_key") or "").strip()

    if provider == "ollama":
        return OllamaClient(model=model, base_url=base_url)
    if provider in _OPENAI_COMPAT_PROVIDERS:
        return OpenAICompatClient(
            api_key=api_key,
            model=model,
            base_url=base_url,
            name=provider,
        )
    if provider == "anthropic":
        return AnthropicClient(api_key=api_key, model=model, base_url=base_url)
    if provider == "gemini":
        return GeminiClient(api_key=api_key, model=model, base_url=base_url)
    return None


__all__ = [
    "AnthropicClient",
    "GeminiClient",
    "LLMClient",
    "OllamaClient",
    "OpenAICompatClient",
    "PROVIDERS",
    "get_client",
]
