"""LaTeX escaping, template rendering, PDF compilation, and context builder."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import jinja2
import pypdf

from resume_builder import paths
from resume_builder.certs import cert_priority

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


class LatexError(Exception):
    """Raised when LaTeX compilation fails."""


_ESCAPE_MAP = {
    "\\": r"\textbackslash{}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "—": "---",
    "–": "--",
    "·": "|",
}

_ESCAPE_RE = re.compile(r"[\\~^&%$#_{}—–·]")

_URL_ESCAPE_MAP = {
    "%": r"\%",
    "#": r"\#",
    "&": r"\&",
    "_": r"\_",
    "~": r"\~{}",
}

_URL_ESCAPE_RE = re.compile(r"[%#&_~]")


def latex_escape(s: Optional[str]) -> str:
    """
    Escape LaTeX special characters, normalize dashes/middle-dot, and strip control chars.
    """
    if s is None:
        return ""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(s))
    return _ESCAPE_RE.sub(lambda m: _ESCAPE_MAP[m.group(0)], text)


def latex_url_escape(s: Optional[str]) -> str:
    """Escape only % # & _ ~ for \\href targets in hyperref."""
    if s is None:
        return ""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(s))
    return _URL_ESCAPE_RE.sub(lambda m: _URL_ESCAPE_MAP[m.group(0)], text)


def get_jinja_env() -> jinja2.Environment:
    """Return configured Jinja2 environment with LaTeX-safe delimiters."""
    env = jinja2.Environment(
        block_start_string="((*",
        block_end_string="*))",
        variable_start_string="(((",
        variable_end_string=")))",
        comment_start_string="((=",
        comment_end_string="=))",
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,
        undefined=jinja2.StrictUndefined,
        loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)),
    )
    env.filters["e"] = latex_escape
    env.filters["url"] = latex_url_escape
    return env


def tectonic_bin() -> Optional[str]:
    """Search PATH, then paths.bin_dir(), for tectonic / tectonic.exe."""
    for name in ("tectonic", "tectonic.exe"):
        found = shutil.which(name)
        if found:
            return found
    bdir = paths.bin_dir()
    for name in ("tectonic", "tectonic.exe"):
        candidate = bdir / name
        if candidate.is_file() and (os.name == "nt" or os.access(candidate, os.X_OK)):
            return str(candidate)
    return None


def _display_url(url: str) -> str:
    """Strip scheme and trailing slash for compact link display."""
    return re.sub(r"^https?://(www\.)?", "", url).rstrip("/")


def _split_bullets(text: str) -> List[str]:
    """Split a paragraph into sentence-style bullet items."""
    raw = [b.strip() for b in re.split(r"\.\s+", text.strip()) if b.strip()]
    return [b if b.endswith(".") else f"{b}." for b in raw]


def _normalize_bullets(raw: Any) -> List[str]:
    """Normalize bullets field (list or string) to a clean list of strings."""
    if isinstance(raw, list):
        return [str(b).strip() for b in raw if str(b).strip()]
    if isinstance(raw, str) and raw.strip():
        return _split_bullets(raw)
    return []


def build_context(
    profile: dict,
    tailored: Optional[dict] = None,
    compact: bool = False,
    max_projects: int = 6,
    bullets_per_project: int = 2,
    max_certs: int = 10,
    max_achievements: Optional[int] = None,
    max_leadership: Optional[int] = None,
    bullets_per_experience: Optional[int] = None,
) -> dict:
    """
    Build template context dictionary from the user profile and optional tailored overrides.
    """
    profile = profile or {}
    tailored = tailored or {}

    raw_contact = profile.get("contact") or {}
    linkedin = str(raw_contact.get("linkedin") or "").strip()
    github = str(raw_contact.get("github") or "").strip()
    website = str(raw_contact.get("website") or "").strip()

    contact = {
        "name": str(raw_contact.get("name") or "").strip(),
        "headline": str(raw_contact.get("headline") or "").strip(),
        "email": str(raw_contact.get("email") or "").strip(),
        "phone": str(raw_contact.get("phone") or "").strip(),
        "location": str(raw_contact.get("location") or "").strip(),
        "linkedin": linkedin,
        "linkedin_display": _display_url(linkedin),
        "github": github,
        "github_display": _display_url(github),
        "website": website,
        "website_display": _display_url(website),
    }

    summary = tailored.get("summary")
    if summary is None:
        summary = str(profile.get("summary") or "").strip()

    education = []
    for edu in profile.get("education") or []:
        if not isinstance(edu, dict):
            continue
        education.append(
            {
                "institution": str(edu.get("institution") or "").strip(),
                "location": str(edu.get("location") or "").strip(),
                "degree": str(edu.get("degree") or "").strip(),
                "period": str(edu.get("period") or "").strip(),
                "score": str(edu.get("score") or "").strip(),
            }
        )

    if "skills_groups" in tailored:
        skills_groups = [
            {
                "name": str(g.get("name") or "").strip(),
                "items": str(g.get("items") or "").strip(),
            }
            for g in (tailored["skills_groups"] or [])
            if isinstance(g, dict)
        ]
    else:
        group_order: List[str] = []
        group_items: Dict[str, List[str]] = {}
        for s in profile.get("skills") or []:
            if not isinstance(s, dict):
                continue
            grp = str(s.get("group") or s.get("tier") or "Other").strip() or "Other"
            s_name = str(s.get("name") or "").strip()
            if not s_name:
                continue
            if grp not in group_items:
                group_order.append(grp)
                group_items[grp] = []
            group_items[grp].append(s_name)
        skills_groups = [
            {"name": grp, "items": ", ".join(group_items[grp])}
            for grp in group_order
        ]

    experience = []
    exp_source = tailored["experience"] if "experience" in tailored else (profile.get("experience") or [])
    for item in exp_source:
        if not isinstance(item, dict):
            continue
        raw_tech = item.get("tech")
        if isinstance(raw_tech, list):
            tech_items = [str(t).strip() for t in raw_tech if str(t).strip()]
            tech_line = f"Tech: {', '.join(tech_items)}" if tech_items else ""
        else:
            tech_line = str(raw_tech or "").strip()
        exp_bullets = _normalize_bullets(item.get("bullets"))
        if bullets_per_experience is not None:
            exp_bullets = exp_bullets[:bullets_per_experience]
        experience.append(
            {
                "company": str(item.get("company") or item.get("title") or "").strip(),
                "role": str(item.get("role") or "").strip(),
                "period": str(item.get("period") or "").strip(),
                "bullets": exp_bullets,
                "tech": tech_line,
            }
        )

    projects = []
    if "projects" in tailored:
        for p in (tailored["projects"] or [])[:max_projects]:
            if not isinstance(p, dict):
                continue
            raw_tech = p.get("tech") if "tech" in p else p.get("tech_stack")
            tech_str = ", ".join(str(t) for t in raw_tech if t) if isinstance(raw_tech, list) else str(raw_tech or "")
            url = str(p.get("url") or p.get("github_url") or "").strip()
            projects.append(
                {
                    "name": str(p.get("name") or p.get("title") or "").strip(),
                    "subtitle": str(p.get("subtitle") or "").strip(),
                    "tech": tech_str.strip(),
                    "url": url,
                    "bullets": _normalize_bullets(p.get("bullets"))[:bullets_per_project],
                }
            )
    else:
        included = [
            p for p in (profile.get("projects") or [])
            if isinstance(p, dict) and p.get("include", True) is not False
        ]
        featured = [p for p in included if p.get("featured")]
        non_featured = [p for p in included if not p.get("featured")]
        for p in (featured + non_featured)[:max_projects]:
            raw_title = str(p.get("title") or "").strip()
            if " \u2014 " in raw_title:
                p_name, p_sub = raw_title.split(" \u2014 ", 1)
            elif " - " in raw_title:
                p_name, p_sub = raw_title.split(" - ", 1)
            else:
                p_name, p_sub = raw_title, ""
            bullets = _normalize_bullets(p.get("bullets"))
            if not bullets:
                bullets = _normalize_bullets(p.get("description"))
            tech_stack = p.get("tech_stack") or []
            tech_str = ", ".join(str(t) for t in tech_stack if t) if isinstance(tech_stack, list) else str(tech_stack)
            url = str(p.get("url") or p.get("github_url") or "").strip()
            projects.append(
                {
                    "name": p_name.strip(),
                    "subtitle": p_sub.strip(),
                    "tech": tech_str.strip(),
                    "url": url,
                    "bullets": bullets[:bullets_per_project],
                }
            )

    raw_achievements = (
        tailored["achievements"]
        if "achievements" in tailored
        else (profile.get("achievements") or [])
    )
    achievements = [str(a).strip() for a in raw_achievements if str(a).strip()]
    if max_achievements is not None:
        achievements = achievements[:max_achievements]

    if "certifications" in tailored:
        certifications = [
            (c.get("title", "") if isinstance(c, dict) else str(c)).strip()
            for c in (tailored["certifications"] or [])[:max_certs]
        ]
        certifications = [c for c in certifications if c]
    else:
        raw_certs = list(profile.get("certificates") or [])
        raw_certs.sort(
            key=lambda c: (
                -cert_priority(c.get("title", "") if isinstance(c, dict) else str(c)),
                -int(str(c.get("year", "0000")) if (isinstance(c, dict) and str(c.get("year", "")).isdigit()) else 0),
                (c.get("title", "") if isinstance(c, dict) else str(c)).lower(),
            )
        )
        certifications = [
            (c["title"] if isinstance(c, dict) else str(c)).strip()
            for c in raw_certs[:max_certs]
        ]
        certifications = [c for c in certifications if c]

    if "leadership" in tailored:
        leadership = [str(l).strip() for l in (tailored["leadership"] or []) if str(l).strip()]
        if max_leadership is not None:
            leadership = leadership[:max_leadership]
    else:
        leadership = []
        max_lead = max_leadership if max_leadership is not None else (3 if compact else 4)
        for pos in (profile.get("leadership") or [])[:max_lead]:
            if isinstance(pos, str):
                if pos.strip():
                    leadership.append(pos.strip())
                continue
            if not isinstance(pos, dict):
                continue
            title = str(pos.get("title") or pos.get("organization") or "").strip()
            role = str(pos.get("role") or "").strip()
            period = str(pos.get("period") or "").strip()
            if role and title:
                line = f"{role}, {title}"
            else:
                line = role or title
            if period:
                line = f"{line} ({period})" if line else period
            bullets = _normalize_bullets(pos.get("bullets"))
            if bullets and line:
                line = f"{line} \u2014 {'; '.join(bullets)}"
            if line:
                leadership.append(line)

    keywords_line = tailored.get("keywords_line")

    return {
        "contact": contact,
        "summary": summary,
        "education": education,
        "skills_groups": skills_groups,
        "experience": experience,
        "projects": projects,
        "achievements": achievements,
        "certifications": certifications,
        "leadership": leadership,
        "keywords_line": keywords_line,
        "compact": compact,
    }


def render_tex(context: dict) -> str:
    """Render LaTeX template with the given context."""
    env = get_jinja_env()
    template = env.get_template("resume.tex.j2")
    return template.render(**context)


def detached_console_kwargs() -> dict:
    """
    subprocess kwargs that keep a console child (tectonic, winget) off the server's console.

    On Windows the server often runs as pythonw.exe attached to run.bat's console via
    `start /B`. A console child would join that console, and when the window closes
    (or gets Ctrl+C) Windows kills the child with STATUS_CONTROL_C_EXIT (0xC000013A).
    CREATE_NO_WINDOW gives the child its own hidden console instead.
    """
    if sys.platform != "win32":
        return {"stdin": subprocess.DEVNULL}
    return {"stdin": subprocess.DEVNULL, "creationflags": subprocess.CREATE_NO_WINDOW}


def compile_pdf(tex_str: str, out_dir: Union[str, Path], name: str = "resume") -> Path:
    """
    Compile LaTeX source string to PDF in out_dir using tectonic.
    Raises LatexError with last 40 lines of output on failure.
    """
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    tex_path = out_dir / f"{name}.tex"
    pdf_path = out_dir / f"{name}.pdf"

    tex_path.write_text(tex_str, encoding="utf-8")

    tectonic = tectonic_bin()
    if not tectonic:
        raise LatexError("tectonic binary not found on PATH or in bin directory")

    cmd = [tectonic, "-X", "compile", "--outdir", str(out_dir), str(tex_path)]
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, timeout=300, **detached_console_kwargs()
        )
    except subprocess.TimeoutExpired as exc:
        raise LatexError(f"Tectonic compilation timed out after 300 seconds: {exc}")

    if res.returncode != 0 and (
        "unknown-subcommand" in res.stderr.lower() or "unknown subcommand" in res.stderr.lower()
    ):
        cmd = [tectonic, str(tex_path), "-o", str(out_dir)]
        try:
            res = subprocess.run(
                cmd, capture_output=True, text=True, timeout=300, **detached_console_kwargs()
            )
        except subprocess.TimeoutExpired as exc:
            raise LatexError(f"Tectonic compilation timed out after 300 seconds: {exc}")

    if res.returncode != 0:
        output = (res.stdout or "") + "\n" + (res.stderr or "")
        lines = [line for line in output.splitlines() if line.strip()]
        tail = "\n".join(lines[-40:])
        raise LatexError(f"Tectonic compilation failed (exit code {res.returncode}):\n{tail}")

    if not pdf_path.is_file():
        raise LatexError(f"Expected PDF output not found at {pdf_path}")

    return pdf_path


def page_count(pdf_path: Union[str, Path]) -> Optional[int]:
    """Return number of pages in a PDF file via pypdf, or None on failure."""
    p = Path(pdf_path)
    if not p.is_file():
        return None
    try:
        reader = pypdf.PdfReader(str(p))
        return len(reader.pages)
    except Exception:
        return None


def build_resume(
    profile: dict,
    tailored: Optional[dict] = None,
    out_dir: Optional[Union[str, Path]] = None,
    name: str = "resume",
) -> Tuple[Path, Path]:
    """
    Build resume PDF and TeX file, compacting if initial render exceeds 1 page.
    Returns (pdf_path, tex_path) for the result with the fewest pages.
    """
    resolved_out = Path(out_dir).resolve() if out_dir is not None else Path.cwd()
    resolved_out.mkdir(parents=True, exist_ok=True)

    tex_path = resolved_out / f"{name}.tex"
    pdf_path = resolved_out / f"{name}.pdf"

    attempts = [
        # (compact, max_projects, bullets_per_project, max_certs, max_achievements, max_leadership, bullets_per_experience)
        (False, 6, 2, 10, None, None, None),
        (True, 5, 1, 8, None, None, None),
        (True, 4, 1, 8, None, None, None),
        (True, 4, 1, 6, None, None, None),
        (True, 4, 1, 6, 5, 2, 2),
        (True, 4, 1, 4, 3, 2, 2),
        (True, 3, 1, 4, 3, 2, 2),
    ]

    best_pages = 999
    best_tex: Optional[str] = None
    best_pdf_bytes: Optional[bytes] = None

    for compact_flag, max_p, b_per_p, max_c, max_ach, max_lead, b_per_exp in attempts:
        ctx = build_context(
            profile,
            tailored=tailored,
            compact=compact_flag,
            max_projects=max_p,
            bullets_per_project=b_per_p,
            max_certs=max_c,
            max_achievements=max_ach,
            max_leadership=max_lead,
            bullets_per_experience=b_per_exp,
        )
        current_tex = render_tex(ctx)
        current_pdf = compile_pdf(current_tex, resolved_out, name=name)
        pages = page_count(current_pdf) or 1

        if pages < best_pages:
            best_pages = pages
            best_tex = current_tex
            best_pdf_bytes = current_pdf.read_bytes()

        if pages == 1:
            break

    if best_tex is not None and best_pdf_bytes is not None:
        tex_path.write_text(best_tex, encoding="utf-8")
        pdf_path.write_bytes(best_pdf_bytes)

    return pdf_path, tex_path
