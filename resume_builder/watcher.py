"""Background folder watcher for certificates and project directories."""

import json
import logging
from pathlib import Path
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from resume_builder import certs, generate, llm, lock, paths, projects
from resume_builder.projects import atomic_write_json

logger = logging.getLogger(__name__)


def _dir_key(raw_path: str) -> str:
    return str(Path(raw_path).expanduser().resolve())


def _snapshot_certs(cert_dir: Path) -> Dict[str, List[int]]:
    """Return {relative_posix_path: [size, mtime_int]} for certificates in cert_dir."""
    snap: Dict[str, List[int]] = {}
    for p in sorted(cert_dir.rglob("*")):
        if not p.is_file() or p.name.startswith("."):
            continue
        if p.suffix.lower() not in certs.CERT_EXTS:
            continue
        try:
            st = p.stat()
            rel = p.relative_to(cert_dir).as_posix()
            snap[rel] = [int(st.st_size), int(st.st_mtime)]
        except OSError:
            continue
    return snap


def _snapshot_projects(projects_dir: Path) -> List[str]:
    """Return sorted list of immediate project subfolder names."""
    return projects.scan(projects_dir)


def _load_state(state_path: Path) -> Dict[str, Dict[str, Any]]:
    """Load watch_state.json keyed by folder path."""
    empty: Dict[str, Dict[str, Any]] = {"certs": {}, "projects": {}}
    if not state_path.is_file():
        return empty
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to read watch state %s: %s", state_path, exc)
        return empty
    if not isinstance(raw, dict):
        return empty
    certs_map = raw.get("certs")
    projects_map = raw.get("projects")
    return {
        "certs": certs_map if isinstance(certs_map, dict) else {},
        "projects": projects_map if isinstance(projects_map, dict) else {},
    }


def _save_state(state_path: Path, state: Dict[str, Dict[str, Any]]) -> None:
    atomic_write_json(state_path, state, prefix=".watch_state.")


def apply_changes(settings: Dict[str, Any], changes: Dict[str, List[str]]) -> None:
    """Ingest newly detected projects via projects.describe and rebuild the master resume under a lock."""
    lock_path = paths.data_dir() / "master.lock"
    try:
        with lock.file_lock(lock_path):
            new_projects = list(changes.get("new_projects") or [])
            proj_dir_raw = str((settings or {}).get("projects_dir") or "").strip()
            if new_projects and proj_dir_raw:
                proj_root = Path(proj_dir_raw).expanduser()
                if proj_root.is_dir():
                    existing = projects.load()
                    seen_folders = {
                        p.get("folder", "") for p in existing if p.get("folder")
                    }
                    seen_titles = {
                        p.get("title", "").strip().lower() for p in existing if p.get("title")
                    }
                    client = llm.get_client((settings or {}).get("llm") or {})
                    added_any = False
                    for folder_name in new_projects:
                        if folder_name in seen_folders:
                            continue
                        folder_path = proj_root / folder_name
                        if not folder_path.is_dir():
                            continue
                        try:
                            entry = projects.describe(folder_path, client=client)
                        except Exception as exc:
                            logger.exception("Failed to describe project %s: %s", folder_name, exc)
                            continue
                        seen_folders.add(folder_name)
                        title_key = str(entry.get("title") or "").strip().lower()
                        if title_key and title_key in seen_titles:
                            entry["title"] = f"{entry['title']} ({folder_name})"
                        if entry.get("title"):
                            seen_titles.add(str(entry["title"]).strip().lower())
                        existing.append(entry)
                        added_any = True
                    if added_any:
                        projects.save(existing)

            generate.build_master(settings)
    except Exception as exc:
        logger.exception("Watcher failed while applying changes %s: %s", changes, exc)


class Watcher:
    """Polls configured certificate and project folders, settles changes, and invokes on_change."""

    def __init__(
        self,
        settings_getter: Callable[[], Dict[str, Any]],
        on_change: Optional[Callable[[Dict[str, List[str]]], None]] = None,
        interval: float = 60.0,
        settle: float = 60.0,
    ) -> None:
        self.settings_getter = settings_getter
        self.on_change = on_change
        self.interval = float(interval)
        self.settle = float(settle)
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._missing_logged: Set[str] = set()
        self._poll_lock = threading.Lock()

    def start(self) -> None:
        """Start the background polling thread (idempotent)."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="resume-builder-watcher", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Signal the background polling thread to stop and wait for it to exit."""
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.poll_once()
            except Exception as exc:
                logger.exception("Watcher iteration failed: %s", exc)
            self._stop_event.wait(self.interval)

    def _resolve_active_dirs(
        self, cfg: Dict[str, Any]
    ) -> Tuple[Optional[Tuple[str, Path]], Optional[Tuple[str, Path]]]:
        """Return ((cert_key, cert_path) | None, (proj_key, proj_path) | None) for existing dirs."""
        cert_pair: Optional[Tuple[str, Path]] = None
        cert_raw = str(cfg.get("cert_dir") or "").strip()
        if cert_raw:
            c_path = Path(cert_raw).expanduser()
            c_key = _dir_key(cert_raw)
            if c_path.is_dir():
                if c_key in self._missing_logged:
                    logger.info("Certificates folder available again: %s", c_path)
                    self._missing_logged.discard(c_key)
                cert_pair = (c_key, c_path)
            else:
                if c_key not in self._missing_logged:
                    logger.warning("Certificates folder missing or unavailable: %s", c_path)
                    self._missing_logged.add(c_key)

        proj_pair: Optional[Tuple[str, Path]] = None
        proj_raw = str(cfg.get("projects_dir") or "").strip()
        if proj_raw:
            p_path = Path(proj_raw).expanduser()
            p_key = _dir_key(proj_raw)
            if p_path.is_dir():
                if p_key in self._missing_logged:
                    logger.info("Projects folder available again: %s", p_path)
                    self._missing_logged.discard(p_key)
                proj_pair = (p_key, p_path)
            else:
                if p_key not in self._missing_logged:
                    logger.warning("Projects folder missing or unavailable: %s", p_path)
                    self._missing_logged.add(p_key)

        return cert_pair, proj_pair

    def _collect_snapshots(
        self,
        cert_pair: Optional[Tuple[str, Path]],
        proj_pair: Optional[Tuple[str, Path]],
    ) -> Tuple[Optional[Dict[str, List[int]]], Optional[List[str]]]:
        c_snap = _snapshot_certs(cert_pair[1]) if cert_pair is not None else None
        p_snap = _snapshot_projects(proj_pair[1]) if proj_pair is not None else None
        return c_snap, p_snap

    def _wait_settle(
        self,
        cert_pair: Optional[Tuple[str, Path]],
        proj_pair: Optional[Tuple[str, Path]],
        initial_certs: Optional[Dict[str, List[int]]],
        initial_projects: Optional[List[str]],
    ) -> Tuple[bool, Optional[Dict[str, List[int]]], Optional[List[str]]]:
        """Wait until snapshots remain unchanged for self.settle seconds."""
        if self.settle <= 0:
            return True, initial_certs, initial_projects

        stable_since = time.monotonic()
        last_certs = initial_certs
        last_projects = initial_projects
        step = max(0.05, min(1.0, self.settle))

        while time.monotonic() - stable_since < self.settle:
            if self._stop_event.wait(step):
                return False, last_certs, last_projects
            if cert_pair is not None and not cert_pair[1].is_dir():
                return False, last_certs, last_projects
            if proj_pair is not None and not proj_pair[1].is_dir():
                return False, last_certs, last_projects

            next_certs, next_projects = self._collect_snapshots(cert_pair, proj_pair)
            if next_certs != last_certs or next_projects != last_projects:
                last_certs = next_certs
                last_projects = next_projects
                stable_since = time.monotonic()

        return True, last_certs, last_projects

    def _dispatch_change(self, cfg: Dict[str, Any], changes: Dict[str, List[str]]) -> None:
        try:
            if self.on_change is not None:
                self.on_change(changes)
            else:
                apply_changes(cfg, changes)
        except Exception as exc:
            logger.exception("Watcher on_change callback failed: %s", exc)

    def poll_once(self) -> Optional[Dict[str, List[str]]]:
        """
        Inspect configured folders once.
        First poll per folder path seeds watch_state.json and returns None.
        Missing folders are logged once and never alter saved state.
        Returns {"new_certs": [...], "new_projects": [...]} when new items are detected.
        """
        with self._poll_lock:
            cfg = self.settings_getter() or {}
            cert_pair, proj_pair = self._resolve_active_dirs(cfg)
            if cert_pair is None and proj_pair is None:
                return None

            state_path = paths.watch_state_file()
            state = _load_state(state_path)
            cur_certs, cur_projects = self._collect_snapshots(cert_pair, proj_pair)

            seeded_any = False
            new_certs: List[str] = []
            new_projects: List[str] = []
            state_dirty = False

            if cert_pair is not None and cur_certs is not None:
                c_key = cert_pair[0]
                if c_key not in state["certs"] or not isinstance(state["certs"][c_key], dict):
                    state["certs"][c_key] = cur_certs
                    seeded_any = True
                    state_dirty = True
                else:
                    prev_certs = state["certs"][c_key]
                    new_certs = sorted(set(cur_certs) - set(prev_certs))
                    if cur_certs != prev_certs:
                        state_dirty = True

            if proj_pair is not None and cur_projects is not None:
                p_key = proj_pair[0]
                if p_key not in state["projects"] or not isinstance(state["projects"][p_key], list):
                    state["projects"][p_key] = cur_projects
                    seeded_any = True
                    state_dirty = True
                else:
                    prev_set = set(state["projects"][p_key])
                    new_projects = [p for p in cur_projects if p not in prev_set]
                    if cur_projects != state["projects"][p_key]:
                        state_dirty = True

            if not new_certs and not new_projects:
                if seeded_any or state_dirty:
                    if cert_pair is not None and cur_certs is not None:
                        state["certs"][cert_pair[0]] = cur_certs
                    if proj_pair is not None and cur_projects is not None:
                        state["projects"][proj_pair[0]] = cur_projects
                    _save_state(state_path, state)
                return None

            settled, cur_certs, cur_projects = self._wait_settle(
                cert_pair, proj_pair, cur_certs, cur_projects
            )
            if not settled:
                return None

            # Recompute new items after settle
            if cert_pair is not None and cur_certs is not None and cert_pair[0] in state["certs"]:
                prev_certs = state["certs"][cert_pair[0]]
                new_certs = sorted(set(cur_certs) - set(prev_certs))
                state["certs"][cert_pair[0]] = cur_certs
            if proj_pair is not None and cur_projects is not None and proj_pair[0] in state["projects"]:
                prev_set = set(state["projects"][proj_pair[0]])
                new_projects = [p for p in cur_projects if p not in prev_set]
                state["projects"][proj_pair[0]] = cur_projects

            _save_state(state_path, state)

            if not new_certs and not new_projects:
                return None

            changes = {"new_certs": new_certs, "new_projects": new_projects}
            self._dispatch_change(cfg, changes)
            return changes
