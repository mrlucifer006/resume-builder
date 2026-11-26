"""Localhost HTTP server, REST API, job runner, and folder watcher orchestration."""

import copy
import json
import logging
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote, unquote, urlparse

from resume_builder import (
    __version__,
    certs,
    generate,
    llm,
    lock,
    paths,
    profile,
    projects,
    requirements_check,
    research,
    resume_import,
    settings,
    watcher,
)
from resume_builder.llm import ollama

logger = logging.getLogger(__name__)

MAX_JSON_BYTES = 1024 * 1024  # 1 MB for JSON API bodies
MAX_IMPORT_BYTES = 10 * 1024 * 1024  # 10 MB for PDF upload
ALLOWED_RUN_FILES = {"resume.pdf", "resume.tex", "ats_report.json"}
STATIC_DIR = Path(__file__).resolve().parent / "static"
FAVICON_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    b'<rect width="32" height="32" rx="6" fill="#1f2937"/>'
    b'<text x="16" y="22" text-anchor="middle" font-family="sans-serif" '
    b'font-weight="700" font-size="16" fill="#f9fafb">RB</text>'
    b"</svg>"
)

_JOBS_LOCK = threading.Lock()
_JOBS: Dict[str, Dict[str, Any]] = {}

_EVENTS_LOCK = threading.Lock()
_PENDING_EVENTS: Dict[str, List[str]] = {"new_certs": [], "new_projects": []}


def reset_state_for_tests() -> None:
    """Clear in-memory jobs and pending watcher events (intended for tests)."""
    with _JOBS_LOCK:
        _JOBS.clear()
    with _EVENTS_LOCK:
        _PENDING_EVENTS["new_certs"].clear()
        _PENDING_EVENTS["new_projects"].clear()


def _record_watcher_events(changes: Optional[Dict[str, List[str]]]) -> None:
    """Append newly detected certificates and projects to the unread event buffer."""
    if not isinstance(changes, dict):
        return
    with _EVENTS_LOCK:
        for key in ("new_certs", "new_projects"):
            existing = set(_PENDING_EVENTS[key])
            for item in changes.get(key) or []:
                s = str(item or "").strip()
                if s and s not in existing:
                    existing.add(s)
                    _PENDING_EVENTS[key].append(s)


def _drain_watcher_events() -> Dict[str, List[str]]:
    """Atomically return and clear pending watcher events since the last read."""
    with _EVENTS_LOCK:
        snapshot = {
            "new_certs": list(_PENDING_EVENTS["new_certs"]),
            "new_projects": list(_PENDING_EVENTS["new_projects"]),
        }
        _PENDING_EVENTS["new_certs"].clear()
        _PENDING_EVENTS["new_projects"].clear()
    return snapshot


def _on_watcher_change(changes: Dict[str, List[str]]) -> None:
    """Ingest folder changes, rebuild the master resume, and queue UI events."""
    cfg = settings.load()
    watcher.apply_changes(cfg, changes)
    _record_watcher_events(changes)


def _update_job_progress(job_id: str, progress: Any) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is not None:
            job["progress"] = copy.deepcopy(progress)


def _start_job(worker: Callable[[Callable[[Any], None]], Any]) -> str:
    """Create a tracked background job and return its ID."""
    job_id = uuid.uuid4().hex[:12]
    with _JOBS_LOCK:
        _JOBS[job_id] = {
            "status": "running",
            "started_at": time.monotonic(),
            "finished_at": None,
            "progress": None,
            "result": None,
            "error": None,
        }

    def _runner() -> None:
        try:
            result = worker(lambda prog: _update_job_progress(job_id, prog))
            with _JOBS_LOCK:
                _JOBS[job_id]["status"] = "done"
                _JOBS[job_id]["result"] = result
                _JOBS[job_id]["finished_at"] = time.monotonic()
        except Exception as exc:
            logger.exception("Background job %s failed: %s", job_id, exc)
            with _JOBS_LOCK:
                _JOBS[job_id]["status"] = "error"
                _JOBS[job_id]["error"] = str(exc)
                _JOBS[job_id]["finished_at"] = time.monotonic()

    t = threading.Thread(target=_runner, name=f"rb-job-{job_id}", daemon=True)
    t.start()
    return job_id


def _content_type_for(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        return "application/pdf"
    if ext == ".json":
        return "application/json; charset=utf-8"
    if ext == ".html":
        return "text/html; charset=utf-8"
    return "text/plain; charset=utf-8"


def _merge_settings_patch(current: Dict[str, Any], patch: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Validate and merge a partial settings update, preserving masked or empty API keys."""
    clean_patch = copy.deepcopy(patch)

    if "port" in clean_patch:
        raw_port = clean_patch["port"]
        if isinstance(raw_port, bool):
            return None, "Port must be an integer between 1 and 65535."
        try:
            port_val = int(raw_port)
        except (TypeError, ValueError):
            return None, "Port must be an integer between 1 and 65535."
        if not (1 <= port_val <= 65535):
            return None, "Port must be an integer between 1 and 65535."
        clean_patch["port"] = port_val

    for str_key in ("cert_dir", "projects_dir", "output_dir"):
        if str_key in clean_patch:
            if not isinstance(clean_patch[str_key], str):
                return None, f"{str_key} must be a string."
            clean_patch[str_key] = clean_patch[str_key].strip()

    if "setup_complete" in clean_patch:
        clean_patch["setup_complete"] = bool(clean_patch["setup_complete"])

    if "llm" in clean_patch:
        raw_llm = clean_patch["llm"]
        if not isinstance(raw_llm, dict):
            return None, "llm must be a JSON object."
        cur_key = str((current.get("llm") or {}).get("api_key") or "")
        cur_masked = settings._mask_key(cur_key)
        if "api_key" in raw_llm:
            incoming_key = str(raw_llm.get("api_key") or "")
            if (
                incoming_key == ""
                or (cur_masked and incoming_key == cur_masked)
                or "\u2026" in incoming_key
            ):
                raw_llm["api_key"] = cur_key
        for k in ("provider", "model", "base_url"):
            if k in raw_llm and raw_llm[k] is not None:
                raw_llm[k] = str(raw_llm[k]).strip()

    merged = settings._deep_merge(current, clean_patch)
    return merged, None


def _sync_folder_projects(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return stored projects plus any newly seen folders from projects_dir."""
    items = projects.load()
    proj_raw = str(cfg.get("projects_dir") or "").strip()
    if not proj_raw:
        return items

    proj_root = Path(proj_raw).expanduser()
    if not proj_root.is_dir():
        return items

    seen_folders = {p.get("folder", "") for p in items if p.get("folder")}
    added = False
    for name in projects.scan(proj_root):
        if name in seen_folders:
            continue
        try:
            entry = projects.describe(proj_root / name, client=None)
        except Exception as exc:
            logger.warning("Failed to inspect project folder %s: %s", name, exc)
            continue
        items.append(entry)
        seen_folders.add(name)
        added = True

    if added:
        projects.save(items)
    return items


def _build_runs_payload(cfg: Dict[str, Any], limit: int = 20) -> List[Dict[str, Any]]:
    """Return recent runs enriched with /files/run/ URLs."""
    runs = generate.list_runs(cfg, limit=limit)
    for run in runs:
        folder = str(run.get("folder") or "")
        q_folder = quote(folder)
        run["pdf_url"] = f"/files/run/{q_folder}/resume.pdf" if run.get("pdf") else None
        run["tex_url"] = f"/files/run/{q_folder}/resume.tex" if run.get("tex") else None
        run["ats_url"] = f"/files/run/{q_folder}/ats_report.json"
    return runs


def _run_tailor_worker(
    company: str,
    role: str,
    jd_text: str,
    about: str,
    use_research: bool,
) -> Dict[str, Any]:
    """Execute build_tailored and format the HTTP job result payload."""
    cfg = settings.load()
    res = generate.build_tailored(
        cfg,
        company=company,
        role=role,
        jd=jd_text,
        about=about,
        research=use_research,
    )
    out_path = Path(res["dir"])
    run_folder = out_path.name
    pdf_name = Path(res["pdf"]).name
    tex_name = Path(res["tex"]).name

    research_data = None
    research_file = out_path / "research.json"
    if research_file.is_file():
        try:
            research_data = json.loads(research_file.read_text(encoding="utf-8"))
        except Exception:
            research_data = None

    return {
        "dir": run_folder,
        "run_folder": run_folder,
        "out_dir": res["dir"],
        "pdf_url": f"/files/run/{quote(run_folder)}/{quote(pdf_name)}",
        "tex_url": f"/files/run/{quote(run_folder)}/{quote(tex_name)}",
        "ats_url": f"/files/run/{quote(run_folder)}/ats_report.json",
        "ats": res["ats"],
        "report": res["ats"],
        "research": research_data,
    }


def _run_master_worker(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Build the master resume under the cross-platform master lock."""
    eff_cfg = cfg if isinstance(cfg, dict) else settings.load()
    with lock.file_lock(paths.data_dir() / "master.lock"):
        pdf_path = generate.build_master(eff_cfg)
    return {"pdf": str(pdf_path), "pdf_url": "/files/master"}


def _resolve_safe_run_file(rel: str) -> Tuple[Optional[Path], int, str]:
    """
    Resolve /files/run/<dir>/<filename> strictly inside output_dir/Tailored.
    Returns (resolved_path, http_status_on_error, error_message).
    """
    parts = [unquote(p) for p in rel.split("/") if p]
    if len(parts) != 2:
        return None, 404, "Invalid file path"

    run_folder, filename = parts
    if (
        "\x00" in run_folder
        or "\x00" in filename
        or ".." in parts
        or "/" in run_folder
        or "\\" in run_folder
        or "/" in filename
        or "\\" in filename
    ):
        return None, 403, "Invalid path"

    if filename not in ALLOWED_RUN_FILES:
        return None, 403, "File type not allowed"

    out_root = settings.output_dir().resolve()
    tailored_dir = (out_root / "Tailored").resolve()
    try:
        target = (tailored_dir / run_folder / filename).resolve()
    except Exception:
        return None, 403, "Invalid path"

    if (
        not target.is_relative_to(out_root)
        or not target.is_relative_to(tailored_dir)
        or target.parent.parent != tailored_dir
    ):
        return None, 403, "Path traversal denied"

    if not target.is_file():
        return None, 404, "File not found"

    return target, 200, ""


class ResumeBuilderHandler(BaseHTTPRequestHandler):
    """HTTP request handler with Host-header DNS-rebinding protection."""

    server_version = "ResumeBuilder/0.1"

    def log_message(self, format: str, *args: Any) -> None:
        logger.info("%s - %s", self.address_string(), format % args)

    def _allowed_hosts(self) -> set[str]:
        port = self.server.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _allowed_origins(self) -> set[str]:
        port = self.server.server_address[1]
        return {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    def _check_host(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self._allowed_hosts():
            self._send_json(403, {"error": "Forbidden host header"})
            return False
        return True

    def _check_csrf(self, expected_content_type: Optional[str] = "application/json") -> bool:
        """Enforce Origin, Sec-Fetch-Site, and Content-Type checks on state-changing requests."""
        origins = self.headers.get_all("Origin")
        if origins:
            allowed_origins = self._allowed_origins()
            for origin in origins:
                if origin.strip() not in allowed_origins:
                    self._send_json(403, {"error": "forbidden origin"})
                    return False

        sec_fetch_sites = self.headers.get_all("Sec-Fetch-Site")
        if sec_fetch_sites:
            for val in sec_fetch_sites:
                if val.strip().lower() == "cross-site":
                    self._send_json(403, {"error": "forbidden cross-site request"})
                    return False

        if expected_content_type is not None:
            ctypes = self.headers.get_all("Content-Type") or []
            if len(ctypes) != 1:
                self._send_json(415, {"error": f"Content-Type must be {expected_content_type}"})
                return False
            ctype = ctypes[0].split(";")[0].strip().lower()
            if ctype != expected_content_type:
                self._send_json(415, {"error": f"Content-Type must be {expected_content_type}"})
                return False

        return True

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, file_path: Path, download_name: Optional[str] = None) -> None:
        data = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", _content_type_for(file_path))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if download_name:
            self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
        self.end_headers()
        self.wfile.write(data)

    def _read_raw_body(self, max_bytes: int, allow_empty: bool = False) -> Optional[bytes]:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            if allow_empty:
                return b""
            self._send_json(400, {"error": "Missing Content-Length header"})
            return None
        try:
            length = int(raw_len)
        except ValueError:
            self._send_json(400, {"error": "Invalid Content-Length header"})
            return None

        if length < 0 or length > max_bytes:
            self._send_json(413, {"error": f"Request body exceeds {max_bytes} bytes limit"})
            return None
        if length == 0:
            if allow_empty:
                return b""
            self._send_json(400, {"error": "Empty request body"})
            return None

        raw = self.rfile.read(length)
        if len(raw) > max_bytes:
            self._send_json(413, {"error": f"Request body exceeds {max_bytes} bytes limit"})
            return None
        return raw

    def _read_json_value(self, allow_empty_object: bool = False) -> Tuple[bool, Any]:
        raw = self._read_raw_body(MAX_JSON_BYTES, allow_empty=allow_empty_object)
        if raw is None:
            return False, None
        if not raw and allow_empty_object:
            return True, {}
        try:
            return True, json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "Invalid JSON body"})
            return False, None

    def _read_json_body(self, allow_empty: bool = False) -> Optional[Dict[str, Any]]:
        ok, data = self._read_json_value(allow_empty_object=allow_empty)
        if not ok:
            return None
        if not isinstance(data, dict):
            self._send_json(400, {"error": "JSON body must be an object"})
            return None
        return data

    def do_GET(self) -> None:
        if not self._check_host():
            return

        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/":
            index_path = STATIC_DIR / "index.html"
            if not index_path.is_file():
                self._send_json(404, {"error": "UI not found"})
                return
            self._send_file(index_path)
            return

        if path == "/favicon.ico":
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml")
            self.send_header("Content-Length", str(len(FAVICON_SVG)))
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            self.wfile.write(FAVICON_SVG)
            return

        if path == "/api/health":
            self._send_json(200, {"app": "resume-builder", "version": __version__})
            return

        if path == "/api/settings":
            self._send_json(200, settings.masked(settings.load()))
            return

        if path == "/api/requirements":
            self._send_json(200, requirements_check.status(settings.load()))
            return

        if path == "/api/ollama/models":
            cfg = settings.load()
            base_url = (query.get("base_url", [""])[0] or "").strip() or str(
                (cfg.get("llm") or {}).get("base_url") or ""
            )
            self._send_json(200, {"models": ollama.list_models(base_url)})
            return

        if path == "/api/profile":
            self._send_json(200, profile.load_stored())
            return

        if path == "/api/folder/check":
            self._handle_folder_check(query)
            return

        if path == "/api/projects":
            self._send_json(200, {"projects": _sync_folder_projects(settings.load())})
            return

        if path == "/api/certificates":
            self._handle_get_certificates()
            return

        if path == "/api/runs":
            self._send_json(200, {"runs": _build_runs_payload(settings.load(), limit=20)})
            return

        if path == "/api/events":
            self._send_json(200, _drain_watcher_events())
            return

        if path.startswith("/api/jobs/"):
            job_id = path[len("/api/jobs/") :].strip("/")
            self._handle_get_job(job_id)
            return

        if path == "/files/master":
            out_root = settings.output_dir().resolve()
            target = (out_root / "Master" / "RESUME.pdf").resolve()
            if not target.is_relative_to(out_root):
                self._send_json(403, {"error": "Path traversal denied"})
                return
            if not target.is_file():
                self._send_json(404, {"error": "Master RESUME.pdf not found"})
                return
            dl_name = target.name if query.get("download", ["0"])[0] == "1" else None
            self._send_file(target, download_name=dl_name)
            return

        if path.startswith("/files/run/"):
            rel = path[len("/files/run/") :]
            target, err_status, err_msg = _resolve_safe_run_file(rel)
            if target is None:
                self._send_json(err_status, {"error": err_msg})
                return
            dl_name = target.name if query.get("download", ["0"])[0] == "1" else None
            self._send_file(target, download_name=dl_name)
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        if not self._check_host():
            return

        path = urlparse(self.path).path
        expected_ctype = "application/pdf" if path == "/api/resume/import" else "application/json"
        if not self._check_csrf(expected_content_type=expected_ctype):
            return

        if path == "/api/settings":
            data = self._read_json_body()
            if data is None:
                return
            merged, err = _merge_settings_patch(settings.load(), data)
            if err is not None or merged is None:
                self._send_json(400, {"error": err or "Invalid settings"})
                return
            settings.save(merged)
            self._send_json(200, settings.masked(settings.load()))
            return

        if path == "/api/requirements/install":
            self._handle_install_requirement()
            return

        if path == "/api/ollama/pull":
            self._handle_ollama_pull()
            return

        if path == "/api/llm/test":
            self._handle_llm_test()
            return

        if path == "/api/resume/import":
            self._handle_resume_import()
            return

        if path == "/api/setup/complete":
            self._handle_setup_complete()
            return

        if path == "/api/tailor":
            self._handle_tailor()
            return

        if path == "/api/research":
            self._handle_research()
            return

        if path == "/api/master":
            job_id = _start_job(lambda _prog: _run_master_worker())
            self._send_json(202, {"job": job_id})
            return

        self._send_json(404, {"error": "Not found"})

    def do_PUT(self) -> None:
        if not self._check_host():
            return
        if not self._check_csrf(expected_content_type="application/json"):
            return

        path = urlparse(self.path).path

        if path == "/api/profile":
            data = self._read_json_body()
            if data is None:
                return
            normalized = profile.normalize(data)
            profile.save(normalized)
            self._send_json(200, profile.load_stored())
            return

        if path == "/api/projects":
            ok, raw = self._read_json_value()
            if not ok:
                return
            if isinstance(raw, dict) and isinstance(raw.get("projects"), list):
                items = raw["projects"]
            elif isinstance(raw, list):
                items = raw
            else:
                self._send_json(400, {"error": "Body must be a list or {\"projects\": [...]}"})
                return
            projects.save(items)
            self._send_json(200, {"projects": projects.load()})
            return

        self._send_json(404, {"error": "Not found"})

    def do_DELETE(self) -> None:
        if not self._check_host():
            return
        if not self._check_csrf(expected_content_type="application/json"):
            return
        self._send_json(404, {"error": "Not found"})

    def do_OPTIONS(self) -> None:
        if not self._check_host():
            return
        self._send_json(405, {"error": "Method not allowed"})

    def _handle_folder_check(self, query: Dict[str, List[str]]) -> None:
        raw_path = (query.get("path", [""])[0] or "").strip()
        kind = (query.get("kind", ["certs"])[0] or "certs").strip().lower()
        if kind not in ("certs", "projects"):
            self._send_json(400, {"error": "kind must be 'certs' or 'projects'"})
            return
        if not raw_path:
            self._send_json(200, {"exists": False, "count": 0, "kind": kind})
            return
        target = Path(raw_path).expanduser()
        if not target.is_dir():
            self._send_json(200, {"exists": False, "count": 0, "kind": kind})
            return
        count = len(certs.list_certs(target)) if kind == "certs" else len(projects.scan(target))
        self._send_json(200, {"exists": True, "count": count, "kind": kind})

    def _handle_get_certificates(self) -> None:
        cfg = settings.load()
        prof = profile.load_stored()
        cert_dir = str(cfg.get("cert_dir") or "").strip()
        overrides = prof.get("certificate_titles") or {}
        hidden = set(prof.get("hidden_certificates") or [])
        listed = certs.list_certs(cert_dir, overrides=overrides) if cert_dir else []
        out = [{**c, "hidden": c["file"] in hidden} for c in listed]
        self._send_json(200, {"certificates": out})

    def _handle_get_job(self, job_id: str) -> None:
        with _JOBS_LOCK:
            job = _JOBS.get(job_id)
            if job is None:
                self._send_json(404, {"error": "Job not found"})
                return
            end_time = job.get("finished_at") or time.monotonic()
            payload = {
                "job": job_id,
                "status": job["status"],
                "progress": copy.deepcopy(job.get("progress")),
                "result": copy.deepcopy(job.get("result")),
                "error": job.get("error"),
                "elapsed": round(max(0.0, end_time - job["started_at"]), 1),
            }
        self._send_json(200, payload)

    def _handle_install_requirement(self) -> None:
        data = self._read_json_body()
        if data is None:
            return
        what = str(data.get("what") or "").strip().lower()
        if what not in ("tectonic", "ollama"):
            self._send_json(400, {"error": "what must be 'tectonic' or 'ollama'"})
            return

        def _worker(on_progress: Callable[[Any], None]) -> Dict[str, Any]:
            if what == "tectonic":
                dest = requirements_check.install_tectonic(on_progress=on_progress)
                return {"ok": True, "path": str(dest)}
            return requirements_check.install_ollama()

        job_id = _start_job(_worker)
        self._send_json(202, {"job": job_id})

    def _handle_ollama_pull(self) -> None:
        data = self._read_json_body()
        if data is None:
            return
        model = str(data.get("model") or "").strip()
        if not model:
            self._send_json(400, {"error": "model is required"})
            return
        cfg = settings.load()
        base_url = str(data.get("base_url") or (cfg.get("llm") or {}).get("base_url") or "").strip()

        def _worker(on_progress: Callable[[Any], None]) -> Dict[str, Any]:
            last_error: List[str] = []

            def _track(evt: Dict[str, Any]) -> None:
                on_progress(evt)
                if evt.get("error"):
                    last_error.append(str(evt["error"]))

            ok = ollama.pull(base_url, model, on_progress=_track)
            if not ok:
                raise RuntimeError(last_error[-1] if last_error else f"Failed to pull model {model}")
            return {"ok": True, "model": model}

        job_id = _start_job(_worker)
        self._send_json(202, {"job": job_id})

    def _handle_llm_test(self) -> None:
        data = self._read_json_body()
        if data is None:
            return
        raw_llm = data.get("llm")
        if not isinstance(raw_llm, dict):
            self._send_json(400, {"error": "llm must be a JSON object"})
            return

        llm_cfg = copy.deepcopy(raw_llm)
        provider = str(llm_cfg.get("provider") or "").strip().lower()
        if provider == "none":
            self._send_json(200, {"ok": True, "message": "Keyword-only mode (no LLM)."})
            return

        api_key = str(llm_cfg.get("api_key") or "")
        stored_cfg = settings.load().get("llm") or {}
        stored_key = str(stored_cfg.get("api_key") or "")
        stored_masked = settings._mask_key(stored_key)
        if stored_key and (
            (stored_masked and api_key == stored_masked) or "\u2026" in api_key
        ):
            llm_cfg["api_key"] = stored_key

        client = llm.get_client(llm_cfg)
        if client is None:
            self._send_json(200, {"ok": False, "message": f"Unsupported LLM provider: {provider}"})
            return

        ok, message = client.check()
        self._send_json(200, {"ok": ok, "message": message})

    def _handle_resume_import(self) -> None:
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/pdf":
            self._send_json(415, {"error": "Content-Type must be application/pdf"})
            return

        raw = self._read_raw_body(MAX_IMPORT_BYTES, allow_empty=False)
        if raw is None:
            return

        cfg = settings.load()
        client = llm.get_client(cfg.get("llm") or {})

        fd, tmp_name = tempfile.mkstemp(prefix=".rb_import_", suffix=".pdf")
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
            result = resume_import.import_resume(tmp_path, client=client)
        finally:
            try:
                tmp_path.unlink()
            except OSError:
                pass

        self._send_json(200, result)

    def _handle_setup_complete(self) -> None:
        if self._read_json_body(allow_empty=True) is None:
            return

        prof = profile.load_stored()
        name = str((prof.get("contact") or {}).get("name") or "").strip()
        if not name:
            self._send_json(400, {"error": "Profile contact name is required before completing setup."})
            return

        cfg = settings.load()
        has_folder = bool(
            str(cfg.get("cert_dir") or "").strip()
            or str(cfg.get("projects_dir") or "").strip()
        )
        if not has_folder:
            self._send_json(400, {"error": "Certificates folder or Projects folder must be configured."})
            return

        provider = str((cfg.get("llm") or {}).get("provider") or "").strip().lower()
        valid_providers = set(llm.PROVIDERS.keys()) | {"none"}
        if provider not in valid_providers:
            self._send_json(400, {"error": "A valid LLM provider must be configured."})
            return

        cfg["setup_complete"] = True
        settings.save(cfg)
        job_id = _start_job(lambda _prog: _run_master_worker(cfg))
        self._send_json(202, {"ok": True, "job": job_id})

    def _handle_tailor(self) -> None:
        data = self._read_json_body()
        if data is None:
            return

        company = str(data.get("company") or "").strip()
        role = str(data.get("role") or "").strip()
        jd_text = str(data.get("jd") or "").strip()
        about = str(data.get("about") or "").strip()
        use_research = bool(data.get("research", True))

        if not (1 <= len(company) <= 120):
            self._send_json(400, {"error": "Company must be 1 to 120 characters."})
            return
        if not (1 <= len(role) <= 120):
            self._send_json(400, {"error": "Role must be 1 to 120 characters."})
            return
        if not (50 <= len(jd_text) <= 30000):
            self._send_json(400, {"error": "Job description must be 50 to 30,000 characters."})
            return
        if len(about) > 10000:
            self._send_json(400, {"error": "About company text must be <= 10,000 characters."})
            return

        job_id = _start_job(
            lambda _prog: _run_tailor_worker(company, role, jd_text, about, use_research)
        )
        self._send_json(202, {"job": job_id})

    def _handle_research(self) -> None:
        data = self._read_json_body()
        if data is None:
            return
        company = str(data.get("company") or "").strip()
        role = str(data.get("role") or "").strip()
        if not (1 <= len(company) <= 120):
            self._send_json(400, {"error": "Company must be 1 to 120 characters."})
            return
        if len(role) > 120:
            self._send_json(400, {"error": "Role must be <= 120 characters."})
            return

        def _worker(_prog: Callable[[Any], None]) -> Dict[str, Any]:
            cfg = settings.load()
            client = llm.get_client(cfg.get("llm") or {})
            return research.research_company(company=company, role=role, client=client)

        job_id = _start_job(_worker)
        self._send_json(202, {"job": job_id})


def create_server(host: str = "127.0.0.1", port: int = 2006) -> ThreadingHTTPServer:
    """Create a ThreadingHTTPServer bound strictly to localhost."""
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError(f"Refusing to bind non-localhost address: {host}")
    return ThreadingHTTPServer((host, port), ResumeBuilderHandler)


def _probe_self_health(port: int, timeout: float = 1.5) -> bool:
    """Return True if an existing resume-builder server answers /api/health on port."""
    url = f"http://127.0.0.1:{port}/api/health"
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8"))
        return isinstance(data, dict) and data.get("app") == "resume-builder"
    except Exception:
        return False


def run(port: Optional[int] = None) -> int:
    """
    Start the local HTTP server and folder watcher on 127.0.0.1:<port>.
    If the port is already used by resume-builder, print the URL and exit 0.
    If used by another program, print the conflict message and exit non-zero.
    """
    target_port = int(port) if port is not None else settings.port()
    try:
        httpd = create_server(host="127.0.0.1", port=target_port)
    except OSError:
        if _probe_self_health(target_port):
            print(f"http://127.0.0.1:{target_port}/")
            return 0
        print(
            f"Port {target_port} is in use by another program. Set RB_PORT to use a different port.",
            file=sys.stderr,
        )
        return 1

    actual_port = httpd.server_address[1]
    folder_watcher = watcher.Watcher(
        settings_getter=settings.load,
        on_change=_on_watcher_change,
    )
    folder_watcher.start()
    print(f"Resume Builder listening at http://127.0.0.1:{actual_port}/")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down Resume Builder server.")
    finally:
        folder_watcher.stop()
        httpd.server_close()
    return 0
