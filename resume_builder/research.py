"""Keyless company web research using DuckDuckGo HTML, Wikipedia REST API, and page fetches."""

import datetime
import html
import json
import logging
import os
import re
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from resume_builder import keywords, paths
from resume_builder.llm.base import LLMClient

logger = logging.getLogger(__name__)

SEARCH_URL = "https://html.duckduckgo.com/html/"
WIKI_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/"

USER_AGENT = "Mozilla/5.0 (compatible; ResumeBuilder/0.1)"
_MAX_FETCH_BYTES = 1024 * 1024
_CACHE_TTL_SECONDS = 7 * 24 * 60 * 60
_MAX_SUMMARY_WORDS = 120

_SKIP_DOMAIN_RE = re.compile(
    r"(?:^|\.)(?:linkedin\.com|(?:glassdoor|indeed)\.[a-z0-9.-]+)$",
    re.IGNORECASE,
)
_IGNORED_HTML_TAGS = {"script", "style", "nav", "footer", "noscript", "svg"}
_BLOCK_HTML_TAGS = {
    "p",
    "div",
    "li",
    "br",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "tr",
    "td",
    "th",
    "section",
    "article",
    "header",
}


def _safe_name(s: str) -> str:
    """Sanitize a string into an ASCII cache key matching [A-Za-z0-9_-]."""
    normalized = unicodedata.normalize("NFKD", str(s or ""))
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", ascii_only)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_-")
    return cleaned


def _unwrap_ddg_url(raw_href: str) -> str:
    """Unwrap DuckDuckGo /l/?uddg=... redirect links and validate http/https URLs."""
    href = html.unescape(str(raw_href or "")).strip()
    if not href:
        return ""
    if href.startswith("//"):
        href = f"https:{href}"
    elif href.startswith("/"):
        href = f"https://duckduckgo.com{href}"

    try:
        parsed = urllib.parse.urlparse(href)
    except ValueError:
        return ""

    qs = urllib.parse.parse_qs(parsed.query)
    if "uddg" in qs and qs["uddg"]:
        target = qs["uddg"][0].strip()
        try:
            target_parsed = urllib.parse.urlparse(target)
        except ValueError:
            return ""
        if target_parsed.scheme.lower() in ("http", "https") and target_parsed.netloc:
            return target
        return ""

    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return href
    return ""


class _DDGParser(HTMLParser):
    """Parse DuckDuckGo HTML search results (a.result__a and .result__snippet)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: List[Dict[str, str]] = []
        self._in_title_depth = 0
        self._in_snippet_depth = 0
        self._title_tag = ""
        self._snippet_tag = ""
        self._title_parts: List[str] = []
        self._snippet_parts: List[str] = []
        self._current_href = ""

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        classes = set(attr_map.get("class", "").split())

        if self._in_title_depth > 0:
            self._in_title_depth += 1
        elif tag == "a" and "result__a" in classes:
            self._in_title_depth = 1
            self._title_tag = tag
            self._current_href = attr_map.get("href", "")
            self._title_parts = []
            return

        if self._in_snippet_depth > 0:
            self._in_snippet_depth += 1
        elif "result__snippet" in classes:
            self._in_snippet_depth = 1
            self._snippet_tag = tag
            self._snippet_parts = []

    def handle_endtag(self, tag: str) -> None:
        if self._in_title_depth > 0:
            self._in_title_depth -= 1
            if self._in_title_depth == 0:
                title = re.sub(r"\s+", " ", "".join(self._title_parts)).strip()
                url = _unwrap_ddg_url(self._current_href)
                if title and url:
                    self.results.append({"title": title, "url": url, "snippet": ""})
                self._current_href = ""
                self._title_parts = []
                return

        if self._in_snippet_depth > 0:
            self._in_snippet_depth -= 1
            if self._in_snippet_depth == 0:
                snippet = re.sub(r"\s+", " ", "".join(self._snippet_parts)).strip()
                if self.results and not self.results[-1]["snippet"]:
                    self.results[-1]["snippet"] = snippet
                self._snippet_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_title_depth > 0:
            self._title_parts.append(data)
        elif self._in_snippet_depth > 0:
            self._snippet_parts.append(data)


class _TextExtractor(HTMLParser):
    """Extract readable text from HTML while stripping script/style/nav/footer."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag_l = tag.lower()
        if self._skip_depth > 0 or tag_l in _IGNORED_HTML_TAGS:
            self._skip_depth += 1
            return
        if tag_l in _BLOCK_HTML_TAGS:
            self._parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if tag_l in _BLOCK_HTML_TAGS:
            self._parts.append(" ")

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if self._skip_depth == 0 and tag.lower() in _BLOCK_HTML_TAGS:
            self._parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._parts.append(data)

    def get_text(self) -> str:
        return re.sub(r"\s+", " ", "".join(self._parts)).strip()


def search(query: str, max_results: int = 5, timeout: int = 10) -> List[Dict[str, str]]:
    """
    Search DuckDuckGo HTML endpoint via POST q=<query> and return
    [{"title", "url", "snippet"}]. Returns [] on any error.
    """
    q = str(query or "").strip()
    if not q or max_results <= 0:
        return []
    try:
        payload = urllib.parse.urlencode({"q": q}).encode("utf-8")
        req = urllib.request.Request(
            SEARCH_URL,
            data=payload,
            headers={
                "User-Agent": USER_AGENT,
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "text/html,application/xhtml+xml",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status < 200 or resp.status >= 300:
                return []
            raw = resp.read(_MAX_FETCH_BYTES)
            charset = resp.headers.get_content_charset() or "utf-8"
        text = raw.decode(charset, errors="replace")
        parser = _DDGParser()
        parser.feed(text)
        parser.close()
        return parser.results[:max_results]
    except urllib.error.HTTPError as exc:
        logger.debug("search(%r) HTTP %s", q, exc.code)
        exc.close()
        return []
    except Exception as exc:
        logger.debug("search(%r) failed: %s", q, exc)
        return []


def wikipedia_summary(name: str, timeout: int = 10) -> str:
    """Fetch the plain-text extract from Wikipedia's REST summary API, or ''."""
    cleaned = str(name or "").strip()
    if not cleaned:
        return ""
    slug = urllib.parse.quote(cleaned.replace(" ", "_"), safe="")
    url = f"{WIKI_URL.rstrip('/')}/{slug}"
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status < 200 or resp.status >= 300:
                return ""
            raw = resp.read(_MAX_FETCH_BYTES)
        data = json.loads(raw.decode("utf-8", errors="replace"))
        if isinstance(data, dict):
            extract = data.get("extract")
            if isinstance(extract, str):
                return extract.strip()
        return ""
    except urllib.error.HTTPError as exc:
        logger.debug("wikipedia_summary(%r) HTTP %s", cleaned, exc.code)
        exc.close()
        return ""
    except Exception as exc:
        logger.debug("wikipedia_summary(%r) failed: %s", cleaned, exc)
        return ""


def fetch_text(url: str, limit: int = 8000, timeout: int = 10) -> str:
    """
    Fetch visible text from an http/https URL, reading at most 1 MB,
    stripping script/style/nav/footer, collapsing whitespace, and capping length.
    """
    raw_url = str(url or "").strip()
    if not raw_url or limit <= 0:
        return ""
    try:
        parsed = urllib.parse.urlparse(raw_url)
    except ValueError:
        return ""
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return ""

    try:
        req = urllib.request.Request(
            raw_url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
            },
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status < 200 or resp.status >= 300:
                return ""
            ctype = (resp.headers.get_content_type() or "").lower()
            if ctype and not (
                ctype.startswith("text/")
                or ctype in ("application/xhtml+xml", "application/xml")
            ):
                return ""
            raw = resp.read(_MAX_FETCH_BYTES)
            charset = resp.headers.get_content_charset() or "utf-8"

        try:
            body = raw.decode(charset, errors="replace")
        except LookupError:
            body = raw.decode("utf-8", errors="replace")

        if ctype == "text/plain":
            cleaned = re.sub(r"\s+", " ", body).strip()
            return cleaned[:limit]

        extractor = _TextExtractor()
        extractor.feed(body)
        extractor.close()
        return extractor.get_text()[:limit]
    except urllib.error.HTTPError as exc:
        logger.debug("fetch_text(%r) HTTP %s", raw_url, exc.code)
        exc.close()
        return ""
    except Exception as exc:
        logger.debug("fetch_text(%r) failed: %s", raw_url, exc)
        return ""


def _is_blocked_domain(url: str) -> bool:
    try:
        netloc = urllib.parse.urlparse(url).netloc.lower()
    except ValueError:
        return True
    host = netloc.split(":", 1)[0].strip(".")
    if not host:
        return True
    return bool(_SKIP_DOMAIN_RE.search(host))


def _clean_str_list(val: Any) -> List[str]:
    if not isinstance(val, list):
        return []
    out: List[str] = []
    seen = set()
    for item in val:
        s = str(item or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def _cap_words(text: str, max_words: int = _MAX_SUMMARY_WORDS) -> str:
    words = text.split()
    if len(words) <= max_words:
        return text
    return " ".join(words[:max_words]).rstrip(",;:") + "..."


def _empty_result(company: str) -> Dict[str, Any]:
    return {
        "company": company,
        "summary": "",
        "products": [],
        "values": [],
        "tech": [],
        "sources": [],
        "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "used_llm": False,
    }


def _normalize_result(raw: Dict[str, Any], company: str) -> Dict[str, Any]:
    return {
        "company": str(raw.get("company") or company),
        "summary": str(raw.get("summary") or "").strip(),
        "products": _clean_str_list(raw.get("products")),
        "values": _clean_str_list(raw.get("values")),
        "tech": _clean_str_list(raw.get("tech")),
        "sources": _clean_str_list(raw.get("sources")),
        "fetched_at": str(raw.get("fetched_at") or ""),
        "used_llm": bool(raw.get("used_llm", False)),
    }


def _load_cached(cache_file: Path, company: str) -> Optional[Dict[str, Any]]:
    if not cache_file.is_file():
        return None
    try:
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        fetched_raw = str(data.get("fetched_at") or "").strip()
        if not fetched_raw:
            return None
        fetched_dt = datetime.datetime.fromisoformat(fetched_raw.replace("Z", "+00:00"))
        if fetched_dt.tzinfo is None:
            fetched_dt = fetched_dt.replace(tzinfo=datetime.timezone.utc)
        age = (datetime.datetime.now(datetime.timezone.utc) - fetched_dt).total_seconds()
        if age < 0 or age > _CACHE_TTL_SECONDS:
            return None
        return _normalize_result(data, company)
    except Exception:
        return None


def _save_cache(cache_file: Path, data: Dict[str, Any]) -> None:
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{cache_file.stem}.",
            suffix=".tmp",
            dir=str(cache_file.parent),
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
            os.replace(tmp_path, cache_file)
        except Exception:
            try:
                tmp_path.unlink()
            except OSError:
                pass
    except Exception as exc:
        logger.debug("Failed to write research cache %s: %s", cache_file, exc)


def _summarize_with_llm(
    company: str,
    role: str,
    collected_text: str,
    client: LLMClient,
) -> Optional[Dict[str, Any]]:
    system = (
        "You summarize company research from web sources. Use ONLY facts explicitly present "
        "in the provided SOURCES. Never invent products, values, metrics, or technologies. "
        "Return valid JSON only."
    )
    role_line = f"Target Role: {role}\n" if role else ""
    prompt = (
        f"Company: {company}\n"
        f"{role_line}"
        "Summarize what the company does, its products, engineering/company values, "
        "and technologies mentioned in the sources below. Keep summary <= 120 words.\n\n"
        f"SOURCES:\n{collected_text[:12000]}\n\n"
        "Return JSON with this exact shape:\n"
        "{\n"
        '  "summary": "concise factual summary <= 120 words",\n'
        '  "products": ["product or service"],\n'
        '  "values": ["culture or engineering value"],\n'
        '  "tech": ["technology mentioned in sources"]\n'
        "}"
    )
    resp = client.generate_json(prompt=prompt, system=system, timeout=120)
    if not isinstance(resp, dict):
        return None
    summary = _cap_words(str(resp.get("summary") or "").strip(), _MAX_SUMMARY_WORDS)
    if not summary:
        return None
    return {
        "summary": summary,
        "products": _clean_str_list(resp.get("products")),
        "values": _clean_str_list(resp.get("values")),
        "tech": _clean_str_list(resp.get("tech")),
    }


def research_company(
    company: str,
    role: str,
    client: Optional[LLMClient],
    use_cache: bool = True,
) -> Dict[str, Any]:
    """
    Search DuckDuckGo HTML, Wikipedia, and top 3 non-blocked pages for a company,
    returning structured research cached for 7 days. Never raises.
    """
    company_clean = str(company or "").strip()
    role_clean = str(role or "").strip()
    if not company_clean:
        return _empty_result("")

    try:
        cache_file = paths.data_dir() / "research" / f"{_safe_name(company_clean) or 'company'}.json"
        if use_cache:
            cached = _load_cached(cache_file, company_clean)
            if cached is not None:
                return cached

        wiki = wikipedia_summary(company_clean)

        queries = [
            company_clean,
            f"{company_clean} engineering tech stack",
            f"{company_clean} careers culture values",
        ]
        all_results: List[Dict[str, str]] = []
        for q in queries:
            all_results.extend(search(q, max_results=5))

        candidate_urls: List[str] = []
        seen_urls = set()
        for item in all_results:
            url = str(item.get("url") or "").strip()
            if not url or url in seen_urls or _is_blocked_domain(url):
                continue
            seen_urls.add(url)
            candidate_urls.append(url)

        sources: List[str] = []
        page_texts: List[str] = []
        for url in candidate_urls[:6]:
            if len(sources) >= 3:
                break
            text = fetch_text(url)
            if text:
                sources.append(url)
                page_texts.append(text)

        snippets: List[str] = []
        seen_snippets = set()
        for item in all_results:
            snip = str(item.get("snippet") or "").strip()
            if snip and snip not in seen_snippets:
                seen_snippets.add(snip)
                snippets.append(snip)

        corpus_parts: List[str] = []
        if wiki:
            corpus_parts.append(f"Wikipedia:\n{wiki}")
        for idx, text in enumerate(page_texts, start=1):
            corpus_parts.append(f"Page {idx}:\n{text}")
        if snippets:
            corpus_parts.append("Search Snippets:\n" + "\n".join(snippets[:6]))
        collected_text = "\n\n".join(corpus_parts)

        det_summary = wiki if wiki else " ".join(snippets[:3]).strip()
        det_summary = _cap_words(det_summary, _MAX_SUMMARY_WORDS) if det_summary else ""
        det_tech = sorted(keywords.find_skills(collected_text)) if collected_text else []

        summary = det_summary
        products: List[str] = []
        values: List[str] = []
        tech = det_tech
        used_llm = False

        if client is not None and collected_text.strip():
            llm_data = _summarize_with_llm(company_clean, role_clean, collected_text, client)
            if llm_data is not None:
                summary = llm_data["summary"]
                products = llm_data["products"]
                values = llm_data["values"]
                tech = llm_data["tech"]
                used_llm = True

        result = {
            "company": company_clean,
            "summary": summary,
            "products": products,
            "values": values,
            "tech": tech,
            "sources": sources,
            "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "used_llm": used_llm,
        }
        if summary or sources or products or values or tech:
            _save_cache(cache_file, result)
        return result
    except Exception as exc:
        logger.debug("research_company(%r) failed: %s", company_clean, exc)
        return _empty_result(company_clean)


def about_text(r: Dict[str, Any]) -> str:
    """Format a research dict into a single text block for tailor.tailor(..., about=...)."""
    if not isinstance(r, dict):
        return ""
    parts: List[str] = []
    summary = str(r.get("summary") or "").strip()
    if summary:
        parts.append(summary)

    products = _clean_str_list(r.get("products"))
    if products:
        parts.append(f"Products: {', '.join(products)}")

    values = _clean_str_list(r.get("values"))
    if values:
        parts.append(f"Values: {', '.join(values)}")

    tech = _clean_str_list(r.get("tech"))
    if tech:
        parts.append(f"Tech mentioned: {', '.join(tech)}")

    return "\n".join(parts)
