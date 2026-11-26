"""Master and tailored resume generation, ATS optimization pass, and run history."""

import copy
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any, Dict, List, Optional
import unicodedata

from resume_builder import ats, latex, llm, paths, research as research_mod, tailor
from resume_builder import profile as profile_mod
from resume_builder import settings as settings_mod


def safe_name(s: str) -> str:
    """Sanitize a string into an ASCII identifier matching [A-Za-z0-9_-]."""
    normalized = unicodedata.normalize("NFKD", str(s or ""))
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", ascii_only)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_-")
    return cleaned


def _resolve_output_dir(settings: Optional[Dict[str, Any]]) -> Path:
    if isinstance(settings, dict):
        raw = str(settings.get("output_dir") or "").strip()
        if raw:
            return Path(raw).expanduser()
        return paths.default_output_dir()
    return settings_mod.output_dir()


def _atomic_copy_file(src: Path, dest: Path) -> None:
    """Atomically copy src to dest on the same filesystem via temp file + os.replace."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        shutil.copy2(src, tmp_path)
        os.replace(tmp_path, dest)
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def build_master(settings: Optional[Dict[str, Any]] = None) -> Path:
    """
    Build the master resume from the full profile and atomically write
    output_dir/Master/RESUME.pdf.
    """
    cfg = settings if isinstance(settings, dict) else settings_mod.load()
    prof = profile_mod.load_full(cfg)
    master_dir = _resolve_output_dir(cfg) / "Master"
    master_dir.mkdir(parents=True, exist_ok=True)
    target_pdf = master_dir / "RESUME.pdf"
    target_tex = master_dir / "resume.tex"

    with tempfile.TemporaryDirectory(prefix=".master_build_", dir=str(master_dir)) as tmp:
        pdf_path, tex_path = latex.build_resume(profile=prof, out_dir=Path(tmp), name="resume")
        _atomic_copy_file(pdf_path, target_pdf)
        _atomic_copy_file(tex_path, target_tex)

    return target_pdf


def build_tailored(
    settings: Optional[Dict[str, Any]],
    company: str,
    role: str,
    jd: str,
    about: str = "",
    research: bool = True,
) -> Dict[str, Any]:
    """
    Generate a tailored resume PDF/TeX and ATS report under
    output_dir/Tailored/<Company>_<Role>_<YYYY-MM-DD>/ with one ATS optimization retry.
    """
    cfg = settings if isinstance(settings, dict) else settings_mod.load()
    tailored_root = _resolve_output_dir(cfg) / "Tailored"
    tailored_root.mkdir(parents=True, exist_ok=True)

    company_slug = safe_name(company) or "Company"
    role_slug = safe_name(role) or "Role"
    date_str = datetime.date.today().isoformat()
    prefix = f"{company_slug}_{role_slug}"[:68].strip("_") or "Run"
    base_slug = f"{prefix}_{date_str}"

    out_dir = tailored_root / base_slug
    if out_dir.exists():
        counter = 2
        while (tailored_root / f"{base_slug}_{counter}").exists():
            counter += 1
        out_dir = tailored_root / f"{base_slug}_{counter}"
    out_dir.mkdir(parents=True, exist_ok=True)

    prof = profile_mod.load_full(cfg)
    client = llm.get_client(cfg.get("llm") or {})

    effective_about = str(about or "").strip()
    research_data: Optional[Dict[str, Any]] = None
    if research and not effective_about:
        research_data = research_mod.research_company(company=company, role=role, client=client)
        effective_about = research_mod.about_text(research_data)

    t = tailor.tailor(profile=prof, jd=jd, company=company, role=role, client=client, about=effective_about)
    pdf, tex = latex.build_resume(profile=prof, tailored=t, out_dir=out_dir, name="resume")
    rep = ats.score(pdf_path=pdf, jd_text=jd, profile=prof, company=company, role=role)

    if rep.get("score", 0) < 80 and rep.get("missing_supported"):
        retry_dir = out_dir / "_retry_tmp"
        try:
            retry_dir.mkdir(parents=True, exist_ok=True)
            retry_t = tailor.tailor(
                profile=prof,
                jd=jd,
                company=company,
                role=role,
                client=client,
                about=effective_about,
                extra_keywords=rep["missing_supported"],
            )
            retry_pdf, retry_tex = latex.build_resume(
                profile=prof,
                tailored=retry_t,
                out_dir=retry_dir,
                name="resume",
            )
            retry_rep = ats.score(pdf_path=retry_pdf, jd_text=jd, profile=prof, company=company, role=role)
            if retry_rep.get("score", 0) > rep.get("score", 0):
                shutil.copy2(retry_pdf, pdf)
                shutil.copy2(retry_tex, tex)
                rep = retry_rep
                t = retry_t
        finally:
            if retry_dir.is_dir():
                shutil.rmtree(retry_dir, ignore_errors=True)

    (out_dir / "jd.txt").write_text(jd, encoding="utf-8")
    if research_data is not None:
        (out_dir / "research.json").write_text(
            json.dumps(research_data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if effective_about:
        (out_dir / "about_company.txt").write_text(effective_about, encoding="utf-8")

    combined_report = copy.deepcopy(rep)
    meta = t.get("meta", {})
    combined_report["company"] = company
    combined_report["role"] = role
    combined_report["metadata"] = meta
    combined_report["tailor_metadata"] = meta
    combined_report["llm_used"] = meta.get("llm_used", False)
    combined_report["notes"] = meta.get("notes", [])
    (out_dir / "ats_report.json").write_text(
        json.dumps(combined_report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    return {
        "dir": str(out_dir),
        "pdf": str(pdf),
        "tex": str(tex),
        "ats": rep,
    }


def list_runs(settings: Optional[Dict[str, Any]] = None, limit: int = 20) -> List[Dict[str, Any]]:
    """Return metadata for the `limit` most recent tailored resume runs."""
    cfg = settings if isinstance(settings, dict) else settings_mod.load()
    tailored_dir = _resolve_output_dir(cfg) / "Tailored"
    if not tailored_dir.is_dir():
        return []

    dirs = []
    for entry in tailored_dir.iterdir():
        if entry.is_dir() and not entry.name.startswith((".", "_")):
            try:
                dirs.append((entry.stat().st_mtime, entry))
            except OSError:
                continue

    dirs.sort(key=lambda x: -x[0])
    runs: List[Dict[str, Any]] = []
    for mtime, folder in dirs[:limit]:
        report_file = folder / "ats_report.json"
        company = ""
        role = ""
        score_val = None
        if report_file.is_file():
            try:
                rep = json.loads(report_file.read_text(encoding="utf-8"))
                score_val = rep.get("score")
                meta = rep.get("metadata") or rep.get("tailor_metadata") or {}
                company = str(rep.get("company") or meta.get("company") or "")
                role = str(rep.get("role") or meta.get("role") or "")
            except Exception:
                pass

        parts = folder.name.rsplit("_", 1)
        date_str = parts[1] if len(parts) == 2 and len(parts[1]) == 10 else ""
        if not company:
            company = folder.name

        pdf_file = folder / "resume.pdf"
        tex_file = folder / "resume.tex"
        runs.append(
            {
                "dir": folder.name,
                "folder": folder.name,
                "out_dir": str(folder),
                "company": company,
                "role": role,
                "date": date_str,
                "mtime": int(mtime),
                "score": score_val,
                "pdf": str(pdf_file) if pdf_file.is_file() else None,
                "tex": str(tex_file) if tex_file.is_file() else None,
            }
        )
    return runs
