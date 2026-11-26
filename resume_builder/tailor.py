"""Deterministic and LLM-assisted resume tailoring with strict fact guards."""

import json
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from resume_builder.certs import cert_priority
from resume_builder.keywords import SKILL_ALIASES, candidate_skills, contains, extract_keywords, find_skills
from resume_builder.llm.base import LLMClient

logger = logging.getLogger(__name__)

_FIRST_PERSON_RE = re.compile(
    r"(?<![/\w.])(?:i|my|me|mine|myself|i'm|i've|i'll|i'd)(?![/\w.])"
    r"|(?<![/\w])(?:my|me|mine|myself|i'm|i've|i'll|i'd)\b",
    re.IGNORECASE,
)

SKILL_GROUP_MAP: Dict[str, str] = {
    "SQL": "Backend",
    "REST API": "Backend",
    "Backend Development": "Backend",
    "NoSQL": "Cloud DB",
    "CI/CD": "DevOps",
    "Git": "DevOps",
    "Linux": "DevOps",
    "Machine Learning": "AI & Vision",
    "Deep Learning": "AI & Vision",
    "Computer Vision": "AI & Vision",
    "Embedded Systems": "Embedded",
    "IoT": "Embedded",
    "Mobile Development": "Mobile",
    "Object-Oriented Programming": "Core Languages",
    "Python": "Core Languages",
}


def has_first_person(text: str) -> bool:
    """Return True if text contains first-person pronouns (I, my, me, etc.)."""
    if not text:
        return False
    return bool(_FIRST_PERSON_RE.search(text))


def _join_list_or_str(val: Any) -> List[str]:
    if isinstance(val, list):
        return [str(x) for x in val if x]
    if isinstance(val, str) and val:
        return [val]
    return []


def profile_text(profile: dict) -> str:
    """Consolidate all candidate text into one searchable string."""
    if not isinstance(profile, dict):
        return ""
    parts: List[str] = []

    contact = profile.get("contact") or {}
    if isinstance(contact, dict):
        parts.append(str(contact.get("name") or ""))
        parts.append(str(contact.get("headline") or ""))

    parts.append(str(profile.get("summary") or ""))

    for edu in profile.get("education") or []:
        if isinstance(edu, dict):
            parts.append(str(edu.get("institution") or ""))
            parts.append(str(edu.get("degree") or ""))

    for s in profile.get("skills") or []:
        if isinstance(s, dict):
            parts.append(str(s.get("name") or ""))
            parts.append(str(s.get("group") or s.get("tier") or ""))

    for exp in profile.get("experience") or []:
        if isinstance(exp, dict):
            parts.append(str(exp.get("company") or exp.get("title") or ""))
            parts.append(str(exp.get("role") or ""))
            parts.extend(_join_list_or_str(exp.get("bullets")))
            parts.extend(_join_list_or_str(exp.get("tech")))

    for p in profile.get("projects") or []:
        if not isinstance(p, dict) or p.get("include", True) is False:
            continue
        parts.append(str(p.get("title") or ""))
        parts.append(str(p.get("description") or ""))
        parts.extend(_join_list_or_str(p.get("bullets")))
        parts.extend(_join_list_or_str(p.get("tech_stack")))

    for pos in profile.get("leadership") or []:
        if isinstance(pos, dict):
            parts.append(str(pos.get("title") or pos.get("organization") or ""))
            parts.append(str(pos.get("role") or ""))
            parts.extend(_join_list_or_str(pos.get("bullets")))
        elif isinstance(pos, str):
            parts.append(pos)

    for ach in profile.get("achievements") or []:
        if isinstance(ach, str):
            parts.append(ach)

    for cert in profile.get("certificates") or []:
        if isinstance(cert, dict):
            parts.append(str(cert.get("title") or ""))
        else:
            parts.append(str(cert))

    return " ".join(p.strip() for p in parts if str(p).strip())


def score_item(text: str, kw: dict) -> float:
    """Score relevance of a text block against JD keywords (skills=3, terms=1)."""
    if not text:
        return 0.0
    skill_hits = sum(1 for s in kw.get("skills", []) if contains(text, s))
    term_hits = sum(1 for t in kw.get("terms", []) if contains(text, t))
    return float(skill_hits * 3 + term_hits)


def _reorder_skills_groups(
    skills: list,
    kw: dict,
    supported_skills: Optional[List[str]] = None,
) -> List[Dict[str, str]]:
    """
    Ensure supported JD skills appear in skill groups, then sort groups and items
    by relevance score descending while preserving tie order.
    """
    groups_dict: Dict[str, List[str]] = {}
    group_order: List[str] = []

    for s in skills or []:
        if not isinstance(s, dict):
            continue
        grp = str(s.get("group") or s.get("tier") or "Other").strip() or "Other"
        if grp not in groups_dict:
            groups_dict[grp] = []
            group_order.append(grp)
        s_name = str(s.get("name") or "").strip()
        if s_name:
            groups_dict[grp].append(s_name)

    for sk in supported_skills or []:
        already_present = any(contains(", ".join(items), sk) for items in groups_dict.values())
        if not already_present:
            target_group = SKILL_GROUP_MAP.get(sk)
            if target_group and target_group in groups_dict:
                groups_dict[target_group].append(sk)
            else:
                if "Core Competencies" not in groups_dict:
                    groups_dict["Core Competencies"] = []
                    group_order.append("Core Competencies")
                groups_dict["Core Competencies"].append(sk)

    scored_groups = []
    for grp in group_order:
        matched_items = []
        unmatched_items = []
        for item in groups_dict[grp]:
            sc = score_item(item, kw)
            if sc > 0:
                matched_items.append((item, sc))
            else:
                unmatched_items.append(item)

        matched_items.sort(key=lambda x: -x[1])
        reordered = [it[0] for it in matched_items] + unmatched_items
        group_score = sum(it[1] for it in matched_items)
        scored_groups.append({"name": grp, "items": ", ".join(reordered), "_score": group_score})

    scored_groups.sort(key=lambda g: -g["_score"])
    for g in scored_groups:
        del g["_score"]
    return scored_groups


def _rank_top_skills(supported_skills: List[str], jd_text: str, limit: int = 4) -> List[str]:
    """Order supported JD skills by JD mention frequency descending and return top N."""
    if not supported_skills or not jd_text:
        return list(supported_skills[:limit])
    jd_lower = jd_text.lower()

    def _freq(sk: str) -> Tuple[int, str]:
        aliases = [sk.lower()] + [a.lower() for a in SKILL_ALIASES.get(sk, [])]
        count = 0
        for al in aliases:
            count += len(re.findall(rf"(?<![a-z0-9+#.]){re.escape(al)}(?![a-z0-9+#])", jd_lower))
        return (-count, sk)

    return sorted(supported_skills, key=_freq)[:limit]


def _build_deterministic_summary(
    profile_summary: str,
    headline: str,
    role: str,
    company: str,
    supported_skills: List[str],
    jd_text: str,
) -> str:
    """
    Build a concise, role-targeted summary from profile summary/headline and top 4
    supported JD skills. Mentions company only in the final sentence.
    """
    top4 = _rank_top_skills(supported_skills, jd_text, limit=4)
    sents = [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+", (profile_summary or "").strip())
        if s.strip()
    ]

    first_sent = ""
    second_sent = ""
    if sents:
        s0 = sents[0].rstrip(".")
        missing_top = [sk for sk in top4 if not contains(s0, sk)]
        if missing_top:
            first_sent = f"{s0}, with hands-on skills in {', '.join(missing_top)}."
        else:
            first_sent = f"{s0}."
        if len(sents) > 1:
            second_sent = sents[1]
    else:
        base = headline.strip().rstrip(".") if headline.strip() else (f"{role} candidate" if role else "Software professional")
        if top4:
            first_sent = f"{base} with hands-on skills in {', '.join(top4)}."
        else:
            first_sent = f"{base}."

    if company:
        comp_pat = re.compile(re.escape(company), re.IGNORECASE)
        first_sent = re.sub(r"\s{2,}", " ", comp_pat.sub("", first_sent)).strip()
        second_sent = re.sub(r"\s{2,}", " ", comp_pat.sub("", second_sent)).strip()

    parts = [p for p in (first_sent, second_sent) if p]
    if role and company:
        parts.append(f"Seeking the {role} role at {company}.")
    elif role:
        parts.append(f"Seeking the {role} role.")
    return " ".join(parts)


def _split_sentences(text: str) -> List[str]:
    """Split prose into period-terminated bullet strings."""
    raw_b = [b.strip() for b in re.split(r"\.\s+", text.strip()) if b.strip()]
    return [b if b.endswith(".") else f"{b}." for b in raw_b]


def _normalize_item_bullets(raw_bullets: Any, fallback_desc: str = "") -> List[str]:
    if isinstance(raw_bullets, list):
        cleaned = [str(b).strip() for b in raw_bullets if str(b).strip()]
        if cleaned:
            return [b if b.endswith(".") else f"{b}." for b in cleaned]
    if isinstance(raw_bullets, str) and raw_bullets.strip():
        return _split_sentences(raw_bullets)
    if fallback_desc.strip():
        return _split_sentences(fallback_desc)
    return []


def _match_llm_bullets(title_norm: str, by_title: Dict[str, Any]) -> Any:
    if title_norm in by_title:
        return by_title[title_norm]
    for l_title, l_bullets in by_title.items():
        if l_title and (l_title in title_norm or title_norm in l_title):
            return l_bullets
    return None


def _validate_llm_bullets(
    raw_bullets: Any,
    orig_text: str,
    cand_skills: Set[str],
    item_label: str,
    max_bullets: int,
    notes: List[str],
) -> Optional[List[str]]:
    """Enforce fact guard (no invented digits or unverified skills) on LLM bullets."""
    if not isinstance(raw_bullets, list) or not raw_bullets:
        return None
    orig_digits = set(re.findall(r"\d+", orig_text))
    clean_bullets: List[str] = []

    for b in raw_bullets:
        b_str = str(b).strip()
        if not b_str:
            continue
        b_digits = set(re.findall(r"\d+", b_str))
        if not b_digits.issubset(orig_digits):
            notes.append(f"Rejected LLM bullet for '{item_label}': invented digits {b_digits - orig_digits}")
            return None
        b_skills = find_skills(b_str)
        if not b_skills.issubset(cand_skills):
            notes.append(f"Rejected LLM bullet for '{item_label}': unverified skills {b_skills - cand_skills}")
            return None
        if not b_str.endswith("."):
            b_str += "."
        clean_bullets.append(b_str)

    return clean_bullets[:max_bullets] if clean_bullets else None


def _format_leadership(raw_leadership: list) -> List[str]:
    out: List[str] = []
    for pos in (raw_leadership or [])[:4]:
        if isinstance(pos, str):
            if pos.strip():
                out.append(pos.strip())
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
        bullets = _normalize_item_bullets(pos.get("bullets"))
        if bullets and line:
            line = f"{line} \u2014 {'; '.join(bullets)}"
        if line:
            out.append(line)
    return out


def tailor(
    profile: dict,
    jd: str,
    company: str,
    role: str,
    client: Optional[LLMClient] = None,
    about: str = "",
    extra_keywords: Optional[List[str]] = None,
) -> dict:
    """
    Tailor profile data against a target job description.
    Produces a context dictionary ready for latex.build_context.
    """
    profile = profile or {}
    notes: List[str] = []
    kw = extract_keywords(jd, company=company, role=role)
    full_profile_text = profile_text(profile)
    cand_skills = candidate_skills(full_profile_text)

    jd_skills_set = set(kw.get("skills", []))
    supported_jd_skills = sorted(cand_skills.intersection(jd_skills_set))
    matched_skills_set: Set[str] = set(supported_jd_skills)

    if extra_keywords:
        for ek in extra_keywords:
            skill_matches = find_skills(ek)
            if skill_matches:
                matched_skills_set.update(skill_matches.intersection(cand_skills))
            elif ek in cand_skills or contains(full_profile_text, ek):
                matched_skills_set.add(ek)

    matched_skills = sorted(matched_skills_set)
    keywords_line = ", ".join(matched_skills) if matched_skills else None

    # 1. Projects: included only, rank by score + featured bonus, keep top 5
    scored_projects = []
    for p in profile.get("projects") or []:
        if not isinstance(p, dict) or p.get("include", True) is False:
            continue
        p_text = " ".join(
            [
                str(p.get("title") or ""),
                str(p.get("description") or ""),
                " ".join(_join_list_or_str(p.get("bullets"))),
                " ".join(_join_list_or_str(p.get("tech_stack"))),
            ]
        )
        sc = score_item(p_text, kw) + (1.0 if p.get("featured") else 0.0)
        scored_projects.append((p, sc))
    scored_projects.sort(key=lambda x: -x[1])

    selected_projects = []
    for p, _ in scored_projects[:5]:
        raw_title = str(p.get("title") or "").strip()
        if " \u2014 " in raw_title:
            p_name, p_sub = raw_title.split(" \u2014 ", 1)
        elif " - " in raw_title:
            p_name, p_sub = raw_title.split(" - ", 1)
        else:
            p_name, p_sub = raw_title, ""

        desc = str(p.get("description") or "").strip()
        bullets = _normalize_item_bullets(p.get("bullets"), fallback_desc=desc)[:2]
        tech_stack = p.get("tech_stack") or []
        tech_str = ", ".join(str(t) for t in tech_stack if t) if isinstance(tech_stack, list) else str(tech_stack)
        url = str(p.get("url") or p.get("github_url") or "").strip()

        selected_projects.append(
            {
                "title": raw_title,
                "name": p_name.strip(),
                "subtitle": p_sub.strip(),
                "tech": tech_str.strip(),
                "url": url,
                "bullets": bullets,
                "_orig_text": f"{raw_title} {desc} {' '.join(bullets)} {tech_str}",
            }
        )

    # 2. Experience: rank by score, preserve all entries
    scored_exp = []
    for item in profile.get("experience") or []:
        if not isinstance(item, dict):
            continue
        company_name = str(item.get("company") or item.get("title") or "").strip()
        e_text = " ".join(
            [
                company_name,
                str(item.get("role") or ""),
                " ".join(_join_list_or_str(item.get("bullets"))),
                " ".join(_join_list_or_str(item.get("tech"))),
            ]
        )
        scored_exp.append((item, score_item(e_text, kw)))
    scored_exp.sort(key=lambda x: -x[1])

    experience = []
    for item, _ in scored_exp:
        company_name = str(item.get("company") or item.get("title") or "").strip()
        role_name = str(item.get("role") or "").strip()
        period = str(item.get("period") or "").strip()
        bullets = _normalize_item_bullets(item.get("bullets"))
        raw_tech = item.get("tech")
        if isinstance(raw_tech, list):
            tech_items = [str(t).strip() for t in raw_tech if str(t).strip()]
            tech_line = f"Tech: {', '.join(tech_items)}" if tech_items else ""
        else:
            tech_line = str(raw_tech or "").strip()

        experience.append(
            {
                "company": company_name,
                "title": company_name,
                "role": role_name,
                "period": period,
                "bullets": bullets,
                "tech": tech_line,
                "_orig_text": f"{company_name} {role_name} {' '.join(bullets)} {tech_line}",
            }
        )

    # 3. Skills groups reordered with supported JD skills ensured
    skills_groups = _reorder_skills_groups(
        profile.get("skills") or [],
        kw,
        supported_skills=supported_jd_skills,
    )

    # 4. Certifications: rank by relevance + priority, keep top 8
    scored_certs = []
    for c in profile.get("certificates") or []:
        title = str(c.get("title") or "").strip() if isinstance(c, dict) else str(c).strip()
        if not title:
            continue
        total_cert_score = (score_item(title, kw) * 3.0) + cert_priority(title)
        scored_certs.append((title, total_cert_score))
    scored_certs.sort(key=lambda x: -x[1])
    certifications = [title for title, _ in scored_certs[:8]]

    # 5. Leadership
    leadership = _format_leadership(profile.get("leadership") or [])

    # 6. Deterministic role-targeted summary default
    contact = profile.get("contact") or {}
    headline = str(contact.get("headline") or "").strip() if isinstance(contact, dict) else ""
    default_summary = _build_deterministic_summary(
        profile_summary=str(profile.get("summary") or ""),
        headline=headline,
        role=role,
        company=company,
        supported_skills=supported_jd_skills,
        jd_text=jd,
    )
    summary = default_summary

    # 7. Optional LLM enhancement via client.generate_json
    llm_used = False
    if client is not None:
        candidate_data_for_llm = {
            "role_target": f"{role} at {company}",
            "verified_jd_skills": supported_jd_skills,
            "projects": [
                {"title": p["title"], "original_bullets": p["bullets"], "tech_stack": p["tech"]}
                for p in selected_projects
            ],
            "experience": [
                {
                    "title": exp["title"],
                    "role": exp["role"],
                    "original_bullets": exp["bullets"],
                    "tech": exp["tech"],
                }
                for exp in experience
            ],
        }

        system_prompt = (
            "You tailor resumes. Use ONLY facts in CANDIDATE DATA. "
            "Never invent employers, metrics, numbers, dates, tools, or skills. "
            "Never mention skills from the job description that are not in verified_jd_skills or CANDIDATE DATA. "
            "Write summaries in implied-subject resume style WITHOUT first-person pronouns "
            "(never use 'I', 'my', 'me', 'I\\'m', 'I\\'ve', 'myself'); e.g., "
            "'Software engineer specializing in ...'. "
            "You may rephrase, reorder, and emphasise. Output JSON."
        )

        prompt_parts = [
            f"Target Role: {role}",
            f"Target Company: {company}",
            f"Verified candidate skills matching JD (ONLY use these or skills in CANDIDATE DATA): {', '.join(supported_jd_skills)}",
            f"Job Description (excerpt):\n{jd[:6000]}",
        ]
        if about:
            prompt_parts.append(f"About Company (excerpt):\n{about[:1500]}")
        if extra_keywords:
            prompt_parts.append(f"Emphasize truthful candidate skills: {', '.join(extra_keywords)}")
        prompt_parts.append(f"CANDIDATE DATA:\n{json.dumps(candidate_data_for_llm, ensure_ascii=False)}")
        prompt_parts.append(
            "Return a JSON object with this exact shape:\n"
            "{\n"
            '  "summary": "3 sentences, <= 60 words, implied-subject style with NO first-person pronouns (no I/my/me), mentions the role and company naturally",\n'
            '  "projects": [\n'
            '    {"title": exact title from input, "bullets": ["bullet 1 starting with strong action verb, <= 28 words", "bullet 2"]}\n'
            "  ],\n"
            '  "experience": [\n'
            '    {"title": exact company title, "bullets": ["bullet 1 starting with strong action verb, <= 30 words", "bullet 2"]}\n'
            "  ]\n"
            "}"
        )
        response = client.generate_json(prompt="\n\n".join(prompt_parts), system=system_prompt, timeout=180)

        if not isinstance(response, dict):
            notes.append("LLM generation failed or timed out — used deterministic wording")
        else:
            llm_used = True

            llm_summary = response.get("summary")
            if isinstance(llm_summary, str) and llm_summary.strip():
                llm_summary = llm_summary.strip()
                unsupported = find_skills(llm_summary) - cand_skills
                fp_found = has_first_person(llm_summary)
                if unsupported or fp_found:
                    forbidden_list = sorted(unsupported)
                    if unsupported:
                        notes.append(f"Rejected LLM summary: unverified skills {forbidden_list}")
                    if fp_found:
                        notes.append("Rejected LLM summary: contains first-person pronouns")
                    retry_lines = [
                        f"Target Role: {role}",
                        f"Target Company: {company}",
                        f"Base Summary: {default_summary}",
                        f"Verified skills you MAY mention: {', '.join(supported_jd_skills)}",
                        "CRITICAL RULE: Write in implied-subject style with ZERO first-person pronouns "
                        "(NO 'I', 'my', 'me', 'I\\'m', 'I\\'ve', 'myself').",
                    ]
                    if forbidden_list:
                        retry_lines.append(
                            f"FORBIDDEN skills (you MUST NOT mention any of these): {', '.join(forbidden_list)}"
                        )
                    retry_lines.append(
                        'Return JSON: {"summary": "3 sentences, <= 60 words, implied-subject style with NO first-person pronouns, mentions the role and company naturally, ZERO forbidden skills"}'
                    )
                    retry_resp = client.generate_json(
                        prompt="\n".join(retry_lines),
                        system=system_prompt,
                        timeout=120,
                    )
                    retry_summary = retry_resp.get("summary") if isinstance(retry_resp, dict) else None
                    if isinstance(retry_summary, str) and retry_summary.strip():
                        retry_summary = retry_summary.strip()
                        retry_unsupported = find_skills(retry_summary) - cand_skills
                        retry_fp = has_first_person(retry_summary)
                        if retry_unsupported:
                            notes.append(
                                f"Rejected retried LLM summary: unverified skills {sorted(retry_unsupported)} — used deterministic summary"
                            )
                        elif retry_fp:
                            notes.append(
                                "Rejected retried LLM summary: contains first-person pronouns — used deterministic summary"
                            )
                        else:
                            summary = retry_summary
                    else:
                        notes.append("Retried LLM summary missing or malformed — used deterministic summary")
                else:
                    summary = llm_summary
            else:
                notes.append("LLM summary missing or malformed — used deterministic summary")

            llm_projs = response.get("projects", [])
            if isinstance(llm_projs, list):
                projs_by_title = {
                    lp["title"].strip().lower(): lp["bullets"]
                    for lp in llm_projs
                    if isinstance(lp, dict) and isinstance(lp.get("title"), str) and "bullets" in lp
                }
                for p in selected_projects:
                    matched = _match_llm_bullets(p["title"].strip().lower(), projs_by_title)
                    validated = _validate_llm_bullets(matched, p["_orig_text"], cand_skills, p["title"], 2, notes)
                    if validated:
                        p["bullets"] = validated

            llm_exps = response.get("experience", [])
            if isinstance(llm_exps, list):
                exps_by_title = {
                    le["title"].strip().lower(): le["bullets"]
                    for le in llm_exps
                    if isinstance(le, dict) and isinstance(le.get("title"), str) and "bullets" in le
                }
                for exp in experience:
                    matched = _match_llm_bullets(exp["title"].strip().lower(), exps_by_title)
                    validated = _validate_llm_bullets(matched, exp["_orig_text"], cand_skills, exp["title"], 3, notes)
                    if validated:
                        exp["bullets"] = validated

    for p in selected_projects:
        p.pop("_orig_text", None)
    for exp in experience:
        exp.pop("_orig_text", None)

    metadata = {
        "company": company,
        "role": role,
        "keywords": kw,
        "llm_used": llm_used,
        "notes": notes,
    }

    return {
        "summary": summary,
        "skills_groups": skills_groups,
        "experience": experience,
        "projects": selected_projects,
        "certifications": certifications,
        "leadership": leadership,
        "keywords_line": keywords_line,
        "meta": metadata,
        "metadata": metadata,
        "company": company,
        "role": role,
        "keywords": kw,
        "llm_used": llm_used,
        "notes": notes,
    }
