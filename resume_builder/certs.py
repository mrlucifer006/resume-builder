"""Certificate discovery, title formatting, and prioritization."""

import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Union

CERT_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".pdf"}

ACRONYM_MAP = [
    (r"\bAi\b", "AI"),
    (r"\bHcl\b", "HCL"),
    (r"\bGuvi\b", "GUVI"),
    (r"\bAws\b", "AWS"),
    (r"\bCcna\b", "CCNA"),
    (r"\bMatlab\b", "MATLAB"),
    (r"\bNptel\b", "NPTEL"),
    (r"\bIiot\b", "IIoT"),
    (r"\bMongodb\b", "MongoDB"),
    (r"\bCodechef\b", "CodeChef"),
    (r"\bMathworks\b", "MathWorks"),
    (r"\bMl\b", "ML"),
    (r"\bDs\b", "DS"),
    (r"\bHtml\b", "HTML"),
    (r"\bCss3\b", "CSS3"),
    (r"\bJs\b", "JS"),
    (r"\bIot\b", "IoT"),
]

_P5_KEYWORDS = ("1st prize", "winning", "winner", "2nd prize", "best speaker", "milestone")
_P4_PATTERNS = (
    r"\bccna\b",
    r"\baws\b",
    r"\bnptel\b",
    r"\bsamsung\b",
    r"\bmongodb\b",
    r"\bmathworks\b",
    r"\bmatlab\b",
    r"\bcelonis\b",
    r"\binfosys\b",
    r"\budacity\b",
    r"\bcodechef\s*1000\b",
    r"\bcodechef\b",
)
_P1_KEYWORDS = ("completion", "certification", "certificate")
_P_NEG_KEYWORDS = ("participation", "webinar")


def cert_priority(title: str) -> int:
    """
    Calculate priority score for a certificate title:
    +5: 1st Prize, Winning, Winner, 2nd Prize, Best Speaker, Milestone
    +4: CCNA, AWS, NPTEL, Samsung, MongoDB, MathWorks/MATLAB, Celonis, Infosys, Udacity, CodeChef
    +1: Completion, Certification, Certificate
    -3: Participation, Webinar
    """
    if not title:
        return 0
    title_lower = str(title).lower()
    score = 0

    if any(kw in title_lower for kw in _P5_KEYWORDS):
        score += 5
    if any(re.search(pat, title_lower) for pat in _P4_PATTERNS):
        score += 4
    if any(kw in title_lower for kw in _P1_KEYWORDS):
        score += 1
    if any(kw in title_lower for kw in _P_NEG_KEYWORDS):
        score -= 3

    return score


def cert_title(filename: Union[str, Path], overrides: Optional[Dict[str, str]] = None) -> str:
    """
    Convert a certificate filename to a human-readable title.
    Checks overrides by full path, basename, and stem before formatting.
    """
    f_str = str(filename)
    b_name = os.path.basename(f_str)
    stem = Path(f_str).stem

    if overrides:
        if f_str in overrides:
            return overrides[f_str]
        if b_name in overrides:
            return overrides[b_name]
        if stem in overrides:
            return overrides[stem]

    name = b_name
    if "." in name:
        name = name.rsplit(".", 1)[0]

    name = re.sub(r"[_-]page-\d+$", "", name, flags=re.IGNORECASE)
    name = name.replace("_", " ")
    name = re.sub(r"\s+", " ", name).strip()
    name = name.title()

    for pattern, repl in ACRONYM_MAP:
        name = re.sub(pattern, repl, name, flags=re.IGNORECASE)

    return name


def cert_year(path: Union[str, Path]) -> str:
    """Return parent folder name if it is 4 digits, else '0000'."""
    parent_name = Path(path).parent.name
    if parent_name.isdigit() and len(parent_name) == 4:
        return parent_name
    return "0000"


def _relative_year(path: Path, root: Path) -> str:
    """Extract 4-digit year from relative parent folders under root, else '0000'."""
    rel_parts = path.relative_to(root).parts[:-1]
    for part in reversed(rel_parts):
        if part.isdigit() and len(part) == 4:
            return part
    return "0000"


def list_certs(
    cert_dir: Union[str, Path, None],
    overrides: Optional[Dict[str, str]] = None,
) -> List[Dict[str, str]]:
    """
    Recursively list certificates in cert_dir, sorted by year desc then title asc.
    Returns empty list if cert_dir is unset or missing.
    """
    if not cert_dir:
        return []
    root = Path(cert_dir)
    if not root.is_dir():
        return []

    items: List[Dict[str, str]] = []
    for p in root.rglob("*"):
        if not p.is_file() or p.name.startswith("."):
            continue
        if p.suffix.lower() not in CERT_EXTS:
            continue
        rel = p.relative_to(root).as_posix()
        items.append(
            {
                "file": rel,
                "title": cert_title(rel, overrides=overrides),
                "year": _relative_year(p, root),
            }
        )

    items.sort(
        key=lambda c: (
            -(int(c["year"]) if c["year"].isdigit() else 0),
            c["title"].lower(),
            c["file"].lower(),
        )
    )
    return items
