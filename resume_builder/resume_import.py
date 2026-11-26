"""PDF text extraction and structured resume import via LLM or regex fallback."""

import re
from pathlib import Path
from typing import Any, Dict, Optional, Union

import pypdf

from resume_builder import profile
from resume_builder.llm.base import LLMClient

_MIN_TEXT_CHARS = 50

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_LINKEDIN_RE = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9_.-]+/?", re.IGNORECASE)
_GITHUB_RE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[A-Za-z0-9_.-]+/?", re.IGNORECASE)
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[\s.-]?)?"
    r"(?:\(\d{2,4}\)[\s.-]?\d{3,4}[\s.-]?\d{4}"
    r"|\d{3}[\s.-]?\d{3}[\s.-]?\d{4}"
    r"|\d{5}[\s.-]?\d{5}"
    r"|\d{10,13})(?!\d)"
)
_YEAR_RANGE_RE = re.compile(r"^(?:19|20)\d{2}\s*[-\u2013]\s*(?:19|20)\d{2}$")

_SYSTEM_PROMPT = (
    "You are a precise resume parser. Extract ONLY what is explicitly written in the resume text. "
    "Never invent, infer, or add skills, metrics, dates, or experience not present in the text. "
    "Return valid JSON matching the exact schema keys requested."
)


def extract_text(pdf_path: Union[str, Path]) -> str:
    """Extract plain text from a PDF file using pypdf. Returns empty string on failure."""
    path = Path(pdf_path)
    if not path.is_file():
        return ""
    try:
        reader = pypdf.PdfReader(str(path))
        pages = []
        for page in reader.pages:
            text = page.extract_text() or ""
            if text:
                pages.append(text)
        return "\n".join(pages).strip()
    except Exception:
        return ""


def _ensure_https(url: str) -> str:
    cleaned = url.strip().rstrip("/")
    if not cleaned:
        return ""
    if not re.match(r"^https?://", cleaned, re.IGNORECASE):
        return f"https://{cleaned}"
    return cleaned


def _extract_contact_regex(raw_text: str) -> Dict[str, str]:
    """Extract email, phone, linkedin, and github from raw resume text via regex."""
    found: Dict[str, str] = {}

    email_m = _EMAIL_RE.search(raw_text)
    if email_m:
        found["email"] = email_m.group(0).strip()

    for match in _PHONE_RE.finditer(raw_text):
        candidate = match.group(0).strip()
        if _YEAR_RANGE_RE.match(candidate):
            continue
        digits = re.sub(r"\D", "", candidate)
        if 10 <= len(digits) <= 15:
            found["phone"] = candidate
            break

    li_m = _LINKEDIN_RE.search(raw_text)
    if li_m:
        found["linkedin"] = _ensure_https(li_m.group(0))

    gh_m = _GITHUB_RE.search(raw_text)
    if gh_m:
        found["github"] = _ensure_https(gh_m.group(0))

    return found


def _build_import_prompt(raw_text: str) -> str:
    """Build the user prompt asking the LLM to extract structured profile JSON."""
    return (
        "Parse the following resume text into JSON matching this exact schema "
        "(leave missing fields as empty string \"\" or empty list []):\n"
        "{\n"
        '  "contact": {"name": "", "headline": "", "email": "", "phone": "", "location": "", "linkedin": "", "github": "", "website": ""},\n'
        '  "summary": "",\n'
        '  "education": [{"institution": "", "location": "", "degree": "", "period": "", "score": ""}],\n'
        '  "skills": [{"name": "", "group": ""}],\n'
        '  "experience": [{"company": "", "role": "", "period": "", "bullets": [], "tech": []}],\n'
        '  "projects": [{"title": "", "description": "", "bullets": [], "tech_stack": [], "url": ""}],\n'
        '  "leadership": [{"title": "", "role": "", "period": "", "bullets": []}],\n'
        '  "achievements": []\n'
        "}\n\n"
        f"RESUME TEXT:\n{raw_text[:20000]}"
    )


def import_resume(pdf_path: Union[str, Path], client: Optional[LLMClient] = None) -> Dict[str, Any]:
    """
    Extract text from pdf_path and parse it into a normalized profile dict.
    Returns {"profile": dict, "raw_text": str, "warning": str | None}.
    """
    raw_text = extract_text(pdf_path)
    if len(raw_text.strip()) < _MIN_TEXT_CHARS:
        return {
            "profile": profile.empty_profile(),
            "raw_text": raw_text,
            "warning": "no_text",
        }

    if client is not None:
        parsed = client.generate_json(prompt=_build_import_prompt(raw_text), system=_SYSTEM_PROMPT)
        if isinstance(parsed, dict):
            return {
                "profile": profile.normalize(parsed),
                "raw_text": raw_text,
                "warning": None,
            }

    fallback = profile.empty_profile()
    fallback["contact"].update(_extract_contact_regex(raw_text))
    return {
        "profile": fallback,
        "raw_text": raw_text,
        "warning": "no_llm",
    }
