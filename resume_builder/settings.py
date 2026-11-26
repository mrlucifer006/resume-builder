"""Load, save, and mask application settings."""

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict

from resume_builder import paths

DEFAULTS: Dict[str, Any] = {
    "setup_complete": False,
    "port": 2006,
    "cert_dir": "",
    "projects_dir": "",
    "output_dir": "",
    "llm": {
        "provider": "none",
        "model": "",
        "api_key": "",
        "base_url": "",
    },
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Deep-merge override into a copy of base, preserving nested dicts in base."""
    result = copy.deepcopy(base)
    for key, val in override.items():
        if key in result and isinstance(result[key], dict):
            if isinstance(val, dict):
                result[key] = _deep_merge(result[key], val)
        else:
            result[key] = copy.deepcopy(val)
    return result


def load() -> Dict[str, Any]:
    """Load settings.json deep-merged with DEFAULTS."""
    sf = paths.settings_file()
    if not sf.is_file():
        return copy.deepcopy(DEFAULTS)
    try:
        raw = json.loads(sf.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return copy.deepcopy(DEFAULTS)
    if not isinstance(raw, dict):
        return copy.deepcopy(DEFAULTS)
    return _deep_merge(DEFAULTS, raw)


def save(d: Dict[str, Any]) -> None:
    """Atomically write settings.json with mode 600 on POSIX."""
    sf = paths.settings_file()
    sf.parent.mkdir(parents=True, exist_ok=True)
    merged = _deep_merge(DEFAULTS, d if isinstance(d, dict) else {})
    payload = json.dumps(merged, indent=2, ensure_ascii=False) + "\n"

    fd, tmp_name = tempfile.mkstemp(prefix=".settings.", suffix=".tmp", dir=str(sf.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        if os.name == "posix":
            os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, sf)
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _mask_key(key: str) -> str:
    """Mask an API key while keeping short prefix/suffix recognizable."""
    if not key:
        return ""
    if len(key) >= 8:
        return f"{key[:3]}\u2026{key[-4:]}"
    if len(key) > 2:
        return f"{key[:1]}\u2026{key[-1:]}"
    return "\u2026"


def masked(d: Dict[str, Any]) -> Dict[str, Any]:
    """Return a deep copy of settings with llm.api_key masked."""
    result = copy.deepcopy(d)
    llm = result.get("llm")
    if isinstance(llm, dict) and llm.get("api_key"):
        llm["api_key"] = _mask_key(str(llm["api_key"]))
    return result


def port() -> int:
    """Return configured server port: RB_PORT env var, then settings.json, then 2006."""
    env_port = os.environ.get("RB_PORT", "").strip()
    if env_port:
        try:
            val = int(env_port)
            if 1 <= val <= 65535:
                return val
        except ValueError:
            pass

    cfg_port = load().get("port", 2006)
    try:
        val = int(cfg_port)
        if 1 <= val <= 65535:
            return val
    except (TypeError, ValueError):
        pass
    return 2006


def output_dir() -> Path:
    """Return configured output directory or the default output directory."""
    out = str(load().get("output_dir") or "").strip()
    if out:
        return Path(out).expanduser()
    return paths.default_output_dir()
