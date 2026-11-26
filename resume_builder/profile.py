"""User profile schema normalization, atomic persistence, and full profile assembly."""

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set

from resume_builder import certs, paths, projects
from resume_builder.projects import atomic_write_json, clean_str, clean_str_list

_URL_CONTACT_KEYS = ("linkedin", "github", "website")
_URL_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")


def _ensure_https_url(val: str) -> str:
    """Prefix non-empty URL strings lacking a scheme with https://."""
    if not val:
        return ""
    if not _URL_SCHEME_RE.match(val):
        return f"https://{val}"
    return val

CONTACT_KEYS = (
    "name",
    "headline",
    "email",
    "phone",
    "location",
    "linkedin",
    "github",
    "website",
)


def empty_profile() -> Dict[str, Any]:
    """Return a fresh blank profile matching the application schema."""
    return {
        "contact": {k: "" for k in CONTACT_KEYS},
        "summary": "",
        "education": [],
        "skills": [],
        "experience": [],
        "projects": [],
        "leadership": [],
        "achievements": [],
        "certificates": [],
        "certificate_titles": {},
        "hidden_certificates": [],
    }


def _normalize_dict_list(
    raw_list: Any,
    mapper: Callable[[Dict[str, Any]], Optional[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """Map dicts in raw_list through mapper, dropping non-dicts and non-list values."""
    if not isinstance(raw_list, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        mapped = mapper(item)
        if mapped is not None:
            out.append(mapped)
    return out


def normalize(raw: Any) -> Dict[str, Any]:
    """Normalize arbitrary parsed profile data to the strict profile schema."""
    prof = empty_profile()
    if not isinstance(raw, dict):
        return prof

    raw_contact = raw.get("contact")
    if isinstance(raw_contact, dict):
        for k in CONTACT_KEYS:
            val = clean_str(raw_contact.get(k))
            if k in _URL_CONTACT_KEYS:
                val = _ensure_https_url(val)
            prof["contact"][k] = val

    prof["summary"] = clean_str(raw.get("summary"))

    prof["education"] = _normalize_dict_list(
        raw.get("education"),
        lambda item: {
            "institution": clean_str(item.get("institution")),
            "location": clean_str(item.get("location")),
            "degree": clean_str(item.get("degree")),
            "period": clean_str(item.get("period")),
            "score": clean_str(item.get("score")),
        },
    )

    prof["skills"] = _normalize_dict_list(
        raw.get("skills"),
        lambda item: {
            "name": clean_str(item.get("name")),
            "group": clean_str(item.get("group") if item.get("group") is not None else item.get("tier")),
        },
    )

    prof["experience"] = _normalize_dict_list(
        raw.get("experience"),
        lambda item: {
            "company": clean_str(item.get("company") if item.get("company") is not None else item.get("title")),
            "role": clean_str(item.get("role")),
            "period": clean_str(item.get("period")),
            "bullets": clean_str_list(item.get("bullets")),
            "tech": clean_str_list(item.get("tech")),
        },
    )

    prof["projects"] = _normalize_dict_list(
        raw.get("projects"),
        lambda item: projects.normalize_project(item, default_source="resume"),
    )

    prof["leadership"] = _normalize_dict_list(
        raw.get("leadership"),
        lambda item: {
            "title": clean_str(item.get("title") if item.get("title") is not None else item.get("organization")),
            "role": clean_str(item.get("role")),
            "period": clean_str(item.get("period")),
            "bullets": clean_str_list(item.get("bullets")),
        },
    )

    prof["achievements"] = clean_str_list(raw.get("achievements"))

    prof["certificates"] = _normalize_dict_list(
        raw.get("certificates"),
        lambda item: {
            "file": clean_str(item.get("file")),
            "title": clean_str(item.get("title")),
            "year": clean_str(item.get("year")),
        },
    )

    raw_titles = raw.get("certificate_titles")
    if isinstance(raw_titles, dict):
        for k, v in raw_titles.items():
            key = clean_str(k)
            val = clean_str(v)
            if key and val:
                prof["certificate_titles"][key] = val

    prof["hidden_certificates"] = clean_str_list(raw.get("hidden_certificates"))
    return prof


def load_stored() -> Dict[str, Any]:
    """Load profile.json normalized to the schema, or empty_profile() if missing/invalid."""
    pf = paths.profile_file()
    if not pf.is_file():
        return empty_profile()
    try:
        raw = json.loads(pf.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return empty_profile()
    return normalize(raw)


def save(p: Dict[str, Any]) -> None:
    """Normalize and atomically write profile.json (without runtime certificates)."""
    to_save = normalize(p)
    to_save.pop("certificates", None)
    atomic_write_json(paths.profile_file(), to_save, prefix=".profile.")


def load_full(settings: Dict[str, Any]) -> Dict[str, Any]:
    """
    Load stored profile merged with included folder projects (deduplicated by lowercase title)
    and visible certificates from settings['cert_dir'].
    """
    prof = load_stored()

    seen_titles: Set[str] = {
        p["title"].strip().lower()
        for p in prof["projects"]
        if p.get("title", "").strip()
    }
    for proj in projects.load():
        if not proj.get("include", True):
            continue
        title_key = proj.get("title", "").strip().lower()
        if title_key and title_key in seen_titles:
            continue
        if title_key:
            seen_titles.add(title_key)
        prof["projects"].append(proj)

    cfg = settings if isinstance(settings, dict) else {}
    cert_dir_raw = str(cfg.get("cert_dir") or "").strip()
    if cert_dir_raw:
        cert_dir = Path(cert_dir_raw).expanduser()
        if cert_dir.is_dir():
            overrides = prof.get("certificate_titles") or {}
            hidden = set(prof.get("hidden_certificates") or [])
            listed = certs.list_certs(cert_dir, overrides=overrides)
            prof["certificates"] = [c for c in listed if c["file"] not in hidden]
        else:
            prof["certificates"] = []
    else:
        prof["certificates"] = []

    return prof
