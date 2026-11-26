"""Project folder scanning, inspection, description, and storage."""

from collections import Counter
import json
import logging
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from resume_builder import paths
from resume_builder.llm.base import LLMClient

logger = logging.getLogger(__name__)

IGNORE_DIRS: Set[str] = {
    "node_modules",
    "venv",
    ".venv",
    "__pycache__",
}

SKIP_DIRS: Set[str] = {
    "node_modules",
    ".git",
    "venv",
    ".venv",
    "build",
    "dist",
    "__pycache__",
    ".dart_tool",
}

EXT_TECH_MAP: Dict[str, str] = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".dart": "Dart",
    ".java": "Java",
    ".cpp": "C++",
    ".cc": "C++",
    ".cxx": "C++",
    ".hpp": "C++",
    ".c": "C",
    ".h": "C",
    ".php": "PHP",
    ".html": "HTML",
    ".css": "CSS",
    ".rs": "Rust",
    ".go": "Go",
    ".ino": "Arduino",
    ".sql": "SQL",
    ".sh": "Shell",
}

README_CANDIDATES = ("README.md", "readme.md", "README.txt", "readme.txt", "README.Docker.md")

_NPM_DEPS: Tuple[Tuple[str, str, int], ...] = (
    ("react", "React", 45),
    ("next", "Next.js", 45),
    ("vue", "Vue.js", 45),
    ("express", "Express", 35),
    ("typescript", "TypeScript", 35),
    ("tailwind", "Tailwind CSS", 30),
    ("supabase", "Supabase", 30),
)

_PY_DEPS: Tuple[Tuple[str, str], ...] = (
    ("flask", "Flask"),
    ("django", "Django"),
    ("fastapi", "FastAPI"),
    ("tensorflow", "TensorFlow"),
    ("opencv", "OpenCV"),
    ("cv2", "OpenCV"),
    ("ultralytics", "YOLOv8"),
    ("torch", "PyTorch"),
    ("pandas", "Pandas"),
    ("scikit-learn", "Scikit-learn"),
)


def clean_str(val: Any) -> str:
    """Convert scalar values to stripped string, rejecting dicts, lists, and bools."""
    if isinstance(val, bool) or isinstance(val, (dict, list)) or val is None:
        return ""
    return str(val).strip()


def clean_str_list(val: Any) -> List[str]:
    """Convert a list of scalars into stripped non-empty strings; non-lists become []."""
    if not isinstance(val, list):
        return []
    out: List[str] = []
    for item in val:
        s = clean_str(item)
        if s:
            out.append(s)
    return out


def atomic_write_json(target: Path, data: Any, prefix: str = ".tmp.") -> None:
    """Atomically serialize data as UTF-8 JSON to target via temp file + os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def normalize_project(raw: Any, default_source: str = "folder") -> Optional[Dict[str, Any]]:
    """Normalize a raw project entry to the profile project schema; return None for non-dicts."""
    if not isinstance(raw, dict):
        return None

    title = clean_str(raw.get("title") if raw.get("title") is not None else raw.get("name"))
    description = clean_str(raw.get("description"))
    bullets = clean_str_list(raw.get("bullets"))

    raw_stack = raw.get("tech_stack") if raw.get("tech_stack") is not None else raw.get("tech")
    tech_stack = clean_str_list(raw_stack)

    raw_url = raw.get("url") if raw.get("url") is not None else raw.get("github_url")
    url = clean_str(raw_url)

    raw_featured = raw.get("featured")
    featured = raw_featured if isinstance(raw_featured, bool) else False

    raw_include = raw.get("include")
    include = raw_include if isinstance(raw_include, bool) else True

    src = clean_str(raw.get("source")).lower()
    source = src if src in ("resume", "folder") else default_source

    raw_folder = raw.get("folder") if raw.get("folder") is not None else raw.get("source_folder")
    folder = clean_str(raw_folder)

    return {
        "title": title,
        "description": description,
        "bullets": bullets,
        "tech_stack": tech_stack,
        "url": url,
        "featured": featured,
        "include": include,
        "source": source,
        "folder": folder,
    }


def scan(projects_dir: Union[str, Path, None]) -> List[str]:
    """
    Return sorted list of immediate subfolder names in projects_dir,
    skipping dot-folders, node_modules, venv, .venv, and non-directories.
    """
    if not projects_dir:
        return []
    root = Path(projects_dir).expanduser()
    if not root.is_dir():
        return []

    names: List[str] = []
    try:
        for entry in root.iterdir():
            if not entry.is_dir():
                continue
            if entry.name.startswith(".") or entry.name in IGNORE_DIRS:
                continue
            names.append(entry.name)
    except OSError as exc:
        logger.warning("Failed to scan projects dir %s: %s", root, exc)
        return []
    return sorted(names)


def _read_readme(folder: Path, limit: int = 6000) -> str:
    """Locate a README file in folder and return up to `limit` characters."""
    for candidate in README_CANDIDATES:
        p = folder / candidate
        if p.is_file():
            try:
                return p.read_text(encoding="utf-8", errors="replace")[:limit]
            except OSError:
                pass

    try:
        for entry in sorted(folder.iterdir(), key=lambda e: e.name.lower()):
            if entry.is_file() and "readme" in entry.name.lower() and entry.suffix.lower() in {".md", ".txt", ""}:
                return entry.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        pass
    return ""


def _parse_git_remote(folder: Path) -> str:
    """Read folder/.git/config without subprocess and normalize repository URL."""
    git_cfg = folder / ".git" / "config"
    if not git_cfg.is_file():
        return ""

    try:
        text = git_cfg.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""

    in_origin = False
    raw_url = ""
    first_url = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            in_origin = stripped.lower() == '[remote "origin"]'
            continue
        if stripped.lower().startswith("url"):
            m = re.match(r"url\s*=\s*(.+)$", stripped, re.IGNORECASE)
            if m:
                val = m.group(1).strip()
                if not first_url:
                    first_url = val
                if in_origin:
                    raw_url = val
                    break

    chosen = raw_url or first_url
    if not chosen:
        return ""

    ssh_match = re.match(r"^git@([^:]+):(.+?)(?:\.git)?$", chosen)
    if ssh_match:
        host, path = ssh_match.group(1), ssh_match.group(2).lstrip("/")
        return f"https://{host}/{path}"

    ssh_proto = re.match(r"^ssh://(?:[^@]+@)?([^/]+)/(.+?)(?:\.git)?$", chosen)
    if ssh_proto:
        host, path = ssh_proto.group(1), ssh_proto.group(2).lstrip("/")
        return f"https://{host}/{path}"

    if chosen.startswith(("http://", "https://")):
        return re.sub(r"\.git$", "", chosen)

    return ""


def _inspect_manifest(fpath: Path, lower_name: str, tech_scores: Counter) -> None:
    """Score frameworks/tools inferred from well-known manifest files."""
    if lower_name == "pubspec.yaml":
        tech_scores["Flutter"] += 50
        tech_scores["Dart"] += 40
    elif lower_name == "platformio.ini":
        tech_scores["ESP32"] += 50
        tech_scores["PlatformIO"] += 40
    elif lower_name in {"dockerfile", "compose.yaml", "docker-compose.yml", "docker-compose.yaml"}:
        tech_scores["Docker"] += 40
    elif lower_name == "package.json":
        tech_scores["Node.js"] += 35
        try:
            pkg = json.loads(fpath.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            return
        if not isinstance(pkg, dict):
            return
        deps: Dict[str, Any] = {}
        for key in ("dependencies", "devDependencies"):
            if isinstance(pkg.get(key), dict):
                deps.update(pkg[key])
        dep_keys = " ".join(deps.keys()).lower()
        for needle, label, weight in _NPM_DEPS:
            if needle in dep_keys:
                tech_scores[label] += weight
    elif lower_name in {"requirements.txt", "pyproject.toml"}:
        tech_scores["Python"] += 35
        try:
            req_text = fpath.read_text(encoding="utf-8", errors="replace").lower()
        except OSError:
            return
        for needle, label in _PY_DEPS:
            if needle in req_text:
                tech_scores[label] += 40


def _inspect_files(folder: Path) -> Tuple[List[str], Dict[str, int]]:
    """
    Walk folder up to 3 levels deep (skipping build/vendor dirs, max 5000 files).
    Returns (detected_tech_list, extension_counts).
    """
    ext_counts: Counter = Counter()
    tech_scores: Counter = Counter()
    files_seen = 0
    base_parts = len(folder.parts)

    for root_str, dirs, files in os.walk(folder):
        root_path = Path(root_str)
        depth = len(root_path.parts) - base_parts

        if depth >= 3:
            dirs[:] = []
        else:
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]

        for fname in files:
            files_seen += 1
            if files_seen > 5000:
                return [name for name, _ in tech_scores.most_common()], dict(ext_counts)

            fpath = root_path / fname
            suffix = fpath.suffix.lower()
            if suffix:
                ext_counts[suffix] += 1
                if suffix in EXT_TECH_MAP:
                    tech_scores[EXT_TECH_MAP[suffix]] += 1
            _inspect_manifest(fpath, fname.lower(), tech_scores)

    return [name for name, _ in tech_scores.most_common()], dict(ext_counts)


def _trim_words(text: str, max_words: int = 45) -> str:
    """Trim text to at most `max_words` words cleanly."""
    words = text.split()
    if len(words) <= max_words:
        return " ".join(words)
    trimmed = " ".join(words[:max_words]).rstrip(",;:")
    if not trimmed.endswith((".", "!", "?")):
        trimmed += "..."
    return trimmed


def _clean_markdown(line: str) -> str:
    """Strip common Markdown formatting from README prose."""
    text = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", line)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"[`*_~]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _first_readme_paragraph(readme_text: str) -> str:
    """Extract the first meaningful non-heading paragraph from README."""
    if not readme_text:
        return ""
    para_lines: List[str] = []
    for raw in readme_text.splitlines():
        s = raw.strip()
        if not s:
            if para_lines:
                break
            continue
        if s.startswith(("#", "```", "---", "===", "![", "[![", "<img", "<div", "<p", "<h")):
            if para_lines:
                break
            continue
        if s.startswith(("- ", "* ", "+ ")) and not para_lines:
            continue
        cleaned = _clean_markdown(s)
        if cleaned:
            para_lines.append(cleaned)
    return " ".join(para_lines).strip()


def _prettify_folder_name(name: str) -> str:
    """Prettify a folder name into a readable Title Case project name."""
    pretty = re.sub(r"[-_]+", " ", name).strip().title()
    acronyms = (
        (r"\bAi\b", "AI"),
        (r"\bMl\b", "ML"),
        (r"\bIot\b", "IoT"),
        (r"\bApi\b", "API"),
        (r"\bUi\b", "UI"),
        (r"\bCli\b", "CLI"),
        (r"\bQa\b", "QA"),
        (r"\bAiml\b", "AIML"),
    )
    for pat, repl in acronyms:
        pretty = re.sub(pat, repl, pretty)
    return pretty


def _refine_with_llm(
    client: LLMClient,
    folder_name: str,
    detected_tech: List[str],
    ext_counts: Dict[str, int],
    readme: str,
    title: str,
    description: str,
    tech_stack: List[str],
) -> Tuple[str, str, List[str], List[str]]:
    """Ask LLM to summarize folder facts and validate output against grounded facts."""
    facts = {
        "folder_name": folder_name,
        "detected_tech": detected_tech[:12],
        "extension_counts": dict(list(ext_counts.items())[:15]),
        "readme_excerpt": readme[:4000],
    }
    system_prompt = (
        "You summarize software projects for a resume. "
        "Use ONLY the facts in PROJECT FACTS. Never invent technologies, metrics, or features "
        "not supported by detected_tech or readme_excerpt. Output valid JSON."
    )
    user_prompt = (
        f"PROJECT FACTS:\n{json.dumps(facts, ensure_ascii=False)}\n\n"
        "Return JSON with exact keys:\n"
        "{\n"
        '  "title": "concise project title",\n'
        '  "description": "1-2 sentences, <= 45 words, strictly factual",\n'
        '  "bullets": ["up to 2 concise factual resume bullet points"],\n'
        '  "tech_stack": ["up to 6 technologies strictly from detected_tech or README"]\n'
        "}"
    )
    resp = client.generate_json(prompt=user_prompt, system=system_prompt, timeout=120)
    if not isinstance(resp, dict):
        return title, description, tech_stack, []

    raw_title = resp.get("title")
    if isinstance(raw_title, str) and 2 <= len(raw_title.strip()) <= 80:
        title = raw_title.strip()

    raw_desc = resp.get("description")
    if isinstance(raw_desc, str) and len(raw_desc.strip().split()) >= 4:
        description = _trim_words(raw_desc.strip(), 45)

    bullets = clean_str_list(resp.get("bullets"))[:3]

    raw_stack = resp.get("tech_stack")
    if isinstance(raw_stack, list):
        detected_lower = {t.lower() for t in detected_tech}
        readme_lower = readme.lower()
        validated_stack: List[str] = []
        seen_stack: Set[str] = set()
        for item in raw_stack:
            if not isinstance(item, str):
                continue
            s = item.strip()
            if not s or len(s) > 35:
                continue
            s_low = s.lower()
            in_detected = s_low in detected_lower
            in_readme = bool(
                re.search(rf"(?<![a-z0-9]){re.escape(s_low)}(?![a-z0-9])", readme_lower)
            )
            if (in_detected or in_readme) and s_low not in seen_stack:
                seen_stack.add(s_low)
                validated_stack.append(s)
        if validated_stack:
            tech_stack = validated_stack[:6]

    return title, description, tech_stack, bullets


def describe(folder: Union[str, Path], client: Optional[LLMClient] = None) -> Dict[str, Any]:
    """
    Inspect a project folder and generate a structured project entry.
    Uses client if provided (strictly grounded in gathered facts), else deterministic fallback.
    """
    folder = Path(folder)
    readme = _read_readme(folder, limit=6000)
    detected_tech, ext_counts = _inspect_files(folder)
    url = _parse_git_remote(folder)

    title = _prettify_folder_name(folder.name)
    first_para = _first_readme_paragraph(readme)
    if first_para:
        description = _trim_words(first_para, 45)
    elif detected_tech:
        description = f"Project built with {', '.join(detected_tech[:4])}."
    else:
        description = f"Software project from {folder.name}."

    tech_stack = detected_tech[:6]
    bullets: List[str] = []

    if client is not None:
        title, description, tech_stack, bullets = _refine_with_llm(
            client=client,
            folder_name=folder.name,
            detected_tech=detected_tech,
            ext_counts=ext_counts,
            readme=readme,
            title=title,
            description=description,
            tech_stack=tech_stack,
        )

    return {
        "title": title,
        "description": description,
        "bullets": bullets,
        "tech_stack": tech_stack[:6],
        "url": url,
        "featured": False,
        "include": True,
        "source": "folder",
        "folder": folder.name,
    }


def load() -> List[Dict[str, Any]]:
    """Load and normalize ingested folder projects from paths.projects_file()."""
    pf = paths.projects_file()
    if not pf.is_file():
        return []
    try:
        raw = json.loads(pf.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []

    out: List[Dict[str, Any]] = []
    for item in raw:
        norm = normalize_project(item, default_source="folder")
        if norm is not None:
            out.append(norm)
    return out


def save(items: List[Dict[str, Any]]) -> None:
    """Atomically write project entries to paths.projects_file()."""
    normalized: List[Dict[str, Any]] = []
    if isinstance(items, list):
        for item in items:
            norm = normalize_project(item, default_source="folder")
            if norm is not None:
                normalized.append(norm)
    atomic_write_json(paths.projects_file(), normalized, prefix=".projects.")
