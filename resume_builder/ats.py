"""ATS compliance scoring, keyword coverage analysis, and pypdf text extraction."""

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Union

import pypdf

from resume_builder import profile as profile_mod
from resume_builder import settings as settings_mod
from resume_builder.keywords import candidate_skills, contains, extract_keywords
from resume_builder.latex import page_count
from resume_builder.tailor import profile_text

ACTION_VERBS: Set[str] = {
    "accelerated", "accomplished", "achieved", "acquired", "adapted", "administered",
    "advanced", "analyzed", "architected", "assembled", "authored", "automated",
    "boosted", "built", "centralized", "championed", "collaborated", "compiled",
    "completed", "composed", "configured", "constructed", "coordinated", "crafted",
    "created", "debugged", "delivered", "deployed", "designed", "developed",
    "devised", "directed", "documented", "drafted", "engineered", "enhanced",
    "established", "evaluated", "executed", "expanded", "expedited", "fabricated",
    "filed", "formulated", "founded", "generated", "guided", "headed", "implemented",
    "improved", "increased", "initiated", "inspected", "installed", "instituted",
    "integrated", "invented", "investigated", "launched", "lead", "led", "maintained",
    "managed", "mentored", "modeled", "monitored", "negotiated", "operated",
    "optimized", "orchestrated", "organized", "overhauled", "pioneered", "planned",
    "prepared", "presented", "produced", "programmed", "published", "re-engineered",
    "reduced", "refactored", "resolved", "restructured", "revamped", "scaled",
    "scheduled", "secured", "simplified", "solved", "spearheaded", "standardized",
    "streamlined", "structured", "supervised", "synthesized", "systematized", "tested",
    "tracked", "trained", "transformed", "unified", "upgraded", "validated", "verified",
    "contribute", "contributed", "contributing", "design", "designing", "develop",
    "developing", "build", "building", "engineer", "engineering", "create", "creating",
    "implement", "implementing", "leading", "maintain", "maintaining",
    "manage", "managing", "optimize", "optimizing", "organize", "organizing",
}

_BULLET_PREFIXES = ("•", "-", "*", "\u2022", "\u25cf", "\u25cb", "\u25e6", "—")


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


def _infer_header_field(jd_text: str, labels: List[str]) -> str:
    """Extract optional Company:/Position:/Role: header line from JD text."""
    pattern = rf"^\s*(?:{'|'.join(labels)})\s*:\s*(.+)$"
    m = re.search(pattern, jd_text, re.MULTILINE | re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _extract_bullet_lines(resume_text: str) -> List[str]:
    """Extract bullet lines from Experience/Projects sections, falling back to all bullets."""
    section_bullets: List[str] = []
    all_bullets: List[str] = []
    in_exp_or_proj = False

    for line in resume_text.splitlines():
        clean_l = line.strip()
        if not clean_l:
            continue
        upper_l = clean_l.upper()
        if any(h in upper_l for h in ("EXPERIENCE", "PROJECTS")):
            in_exp_or_proj = True
        elif any(h in upper_l for h in ("LEADERSHIP", "CERTIFICATIONS", "EDUCATION", "ACHIEVEMENTS", "PATENT")):
            in_exp_or_proj = False

        extracted = ""
        if clean_l.startswith(_BULLET_PREFIXES):
            extracted = clean_l.lstrip("•-* \t\u2022\u25cf\u25cb\u25e6—").strip()
        elif in_exp_or_proj and (clean_l.startswith(r"\item") or re.match(r"^\d+\.\s+", clean_l)):
            extracted = re.sub(r"^\d+\.\s+", "", clean_l).strip()

        if extracted:
            all_bullets.append(extracted)
            if in_exp_or_proj:
                section_bullets.append(extracted)

    return section_bullets or all_bullets


def score(
    pdf_path: Union[str, Path],
    jd_text: str,
    profile: Optional[dict] = None,
    company: str = "",
    role: str = "",
) -> Dict[str, Any]:
    """
    Score a PDF resume against a Job Description.
    Weights: keyword_coverage 40, hard_skills 25, sections_and_contact 15,
    parseability 10, format 10.
    """
    pdf_path = Path(pdf_path)
    resume_text = extract_text(pdf_path)
    pages = page_count(pdf_path) or 1

    eff_company = company or _infer_header_field(jd_text, ["Company", "Organization"])
    eff_role = role or _infer_header_field(jd_text, ["Position", "Role", "Job Title", "Title"])

    kw = extract_keywords(jd_text, company=eff_company, role=eff_role)
    all_kws = kw.get("all", [])
    jd_skills = kw.get("skills", [])

    # 1. Keyword coverage (40 pts)
    matched_kws = [k for k in all_kws if contains(resume_text, k)]
    missing_kws = [k for k in all_kws if k not in matched_kws]
    kw_ratio = (len(matched_kws) / len(all_kws)) if all_kws else 1.0

    role_tokens = [
        w for w in re.findall(r"[a-z0-9+#]+", eff_role.lower())
        if len(w) >= 2 and w not in {"of", "and", "the", "in", "for", "at", "to", "a", "an"}
    ]
    if role_tokens:
        matched_role_tokens = [
            w for w in role_tokens
            if re.search(rf"(?<![A-Za-z0-9+#]){re.escape(w)}(?![A-Za-z0-9+#])", resume_text, re.IGNORECASE)
        ]
        role_in_resume = len(matched_role_tokens) == len(role_tokens)
        role_ratio = len(matched_role_tokens) / len(role_tokens)
        pts_kw = round(35.0 * kw_ratio + 5.0 * role_ratio, 1)
    else:
        role_in_resume = False
        pts_kw = round(40.0 * kw_ratio, 1)

    # 2. Hard skills (25 pts)
    matched_skills = [s for s in jd_skills if contains(resume_text, s)]
    skill_ratio = (len(matched_skills) / len(jd_skills)) if jd_skills else 1.0
    pts_skills = round(25.0 * skill_ratio, 1)

    # 3. Sections & Contact (15 pts)
    section_targets = ["SUMMARY", "EDUCATION", "SKILLS", "EXPERIENCE", "PROJECTS"]
    found_sections = [
        hdr for hdr in section_targets
        if re.search(rf"\b{re.escape(hdr)}\b", resume_text, re.IGNORECASE)
    ]
    pts_sections = len(found_sections) * 2.0

    email_match = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", resume_text)
    pts_email = 2.5 if email_match else 0.0

    phone_match = re.search(r"(\+?\d[\d\s().-]{7,}\d)", resume_text)
    pts_phone = 2.5 if phone_match else 0.0

    pts_contact_total = round(pts_sections + pts_email + pts_phone, 1)

    # 4. Parseability (10 pts)
    text_len = len(resume_text)
    pts_len = 4.0 if text_len > 800 else 0.0
    has_artifacts = ("\ufffd" in resume_text) or ("(cid:" in resume_text)
    pts_artifacts = 0.0 if has_artifacts else 3.0

    if text_len > 0:
        ascii_count = sum(1 for c in resume_text if 32 <= ord(c) <= 126 or c in "\n\r\t")
        ascii_ratio = ascii_count / text_len
    else:
        ascii_ratio = 0.0
    pts_ascii = 3.0 if ascii_ratio >= 0.95 else 0.0
    pts_parse_total = round(pts_len + pts_artifacts + pts_ascii, 1)

    # 5. Format (10 pts)
    if pages == 1:
        pts_page = 5.0
    elif pages == 2:
        pts_page = 2.0
    else:
        pts_page = 0.0

    word_count = len(resume_text.split())
    pts_word_count = 2.0 if (350 <= word_count <= 800) else 0.0

    bullet_lines = _extract_bullet_lines(resume_text)
    action_verb_count = sum(
        1 for bl in bullet_lines
        if (bl.split() and re.sub(r"[^\w]", "", bl.split()[0].lower()) in ACTION_VERBS)
    )
    action_verb_ratio = (action_verb_count / len(bullet_lines)) if bullet_lines else 0.0
    pts_verbs = 3.0 if (action_verb_ratio >= 0.40 or len(bullet_lines) == 0) else 0.0
    pts_format_total = round(pts_page + pts_word_count + pts_verbs, 1)

    raw_total = pts_kw + pts_skills + pts_contact_total + pts_parse_total + pts_format_total
    total_score = max(0, min(100, round(raw_total)))

    if profile is None:
        try:
            profile = profile_mod.load_full(settings_mod.load())
        except Exception:
            profile = {}

    p_text = profile_text(profile) if profile else ""
    cand_skills = candidate_skills(p_text) if p_text else set()
    missing_supported: List[str] = []
    missing_unsupported: List[str] = []

    for k in missing_kws:
        if k in cand_skills or (p_text and contains(p_text, k)):
            missing_supported.append(k)
        else:
            missing_unsupported.append(k)

    suggestions: List[str] = []
    if missing_supported:
        suggestions.append(
            f"Add supported keywords that you possess but are absent in resume: {', '.join(missing_supported[:6])}"
        )
    if missing_unsupported:
        ordered_unsup = [k for k in missing_unsupported if k in jd_skills] + [
            k for k in missing_unsupported if k not in jd_skills
        ]
        suggestions.append(
            f"Consider learning / only add if you have real experience: {', '.join(ordered_unsup[:8])}"
        )
    if eff_role and not role_in_resume:
        suggestions.append(
            f"Include the target role title ('{eff_role}') in your summary if relevant."
        )
    if pages > 1:
        suggestions.append(f"Resume is {pages} pages; trim content to fit exactly 1 page.")
    if word_count < 350:
        suggestions.append(f"Resume text is light ({word_count} words); expand project bullets.")
    elif word_count > 800:
        suggestions.append(f"Resume text is dense ({word_count} words); tighten wording.")
    if action_verb_ratio < 0.40 and bullet_lines:
        suggestions.append("Ensure more bullet points begin with strong action verbs.")
    if not email_match or not phone_match:
        suggestions.append("Verify contact information (email and phone number) format.")

    role_detail = f", Role in resume: {'Yes' if role_in_resume else 'No'}" if role_tokens else ""
    breakdown = {
        "keyword_coverage": {
            "points": pts_kw,
            "max": 40,
            "detail": f"{len(matched_kws)}/{len(all_kws)} JD keywords present ({kw_ratio * 100:.1f}%){role_detail}",
        },
        "hard_skills": {
            "points": pts_skills,
            "max": 25,
            "detail": f"{len(matched_skills)}/{len(jd_skills)} technical skills matched ({skill_ratio * 100:.1f}%)",
        },
        "sections_and_contact": {
            "points": pts_contact_total,
            "max": 15,
            "detail": f"Sections: {len(found_sections)}/5, Email: {'Yes' if email_match else 'No'}, Phone: {'Yes' if phone_match else 'No'}",
        },
        "parseability": {
            "points": pts_parse_total,
            "max": 10,
            "detail": f"Chars: {text_len}, Clean Unicode: {'Yes' if not has_artifacts else 'No'}, ASCII: {ascii_ratio * 100:.1f}%",
        },
        "format": {
            "points": pts_format_total,
            "max": 10,
            "detail": f"Pages: {pages}, Words: {word_count}, Action Verbs: {action_verb_ratio * 100:.1f}%",
        },
    }

    return {
        "score": total_score,
        "breakdown": breakdown,
        "matched": matched_kws,
        "missing": missing_kws,
        "missing_supported": missing_supported,
        "missing_unsupported": missing_unsupported,
        "role_in_resume": role_in_resume,
        "suggestions": suggestions,
        "pages": pages,
        "disclaimer": "This score is an approximation of ATS keyword-matching, not any vendor's exact algorithm.",
    }
