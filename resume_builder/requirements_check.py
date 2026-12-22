"""System requirement checks and installers for Tectonic and Ollama."""

import importlib.util
import json
import logging
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from typing import Any, Callable, Dict, List, Optional, Tuple

from resume_builder import latex, paths
from resume_builder import settings as settings_mod
from resume_builder.llm import ollama as ollama_mod

logger = logging.getLogger(__name__)

TECTONIC_VERSION = "0.15.0"
_TECTONIC_BASE_URL = (
    f"https://github.com/tectonic-typesetting/tectonic/releases/download/"
    f"tectonic%40{TECTONIC_VERSION}"
)

_TECTONIC_TARGETS: Dict[Tuple[str, str], str] = {
    ("linux", "x86_64"): f"tectonic-{TECTONIC_VERSION}-x86_64-unknown-linux-musl.tar.gz",
    ("linux", "aarch64"): f"tectonic-{TECTONIC_VERSION}-aarch64-unknown-linux-musl.tar.gz",
    ("windows", "x86_64"): f"tectonic-{TECTONIC_VERSION}-x86_64-pc-windows-msvc.zip",
    ("darwin", "x86_64"): f"tectonic-{TECTONIC_VERSION}-x86_64-apple-darwin.tar.gz",
    ("darwin", "aarch64"): f"tectonic-{TECTONIC_VERSION}-aarch64-apple-darwin.tar.gz",
}

OLLAMA_DOWNLOAD_URL = "https://ollama.com/download"
OLLAMA_LINUX_INSTALL_CMD = "curl -fsSL https://ollama.com/install.sh | sh"


def _os_label() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "mac"
    return "linux"


def _normalize_system(system: str) -> str:
    s = (system or "").strip().lower()
    if s in ("linux",):
        return "linux"
    if s in ("windows", "win32"):
        return "windows"
    if s in ("darwin", "mac", "macos"):
        return "darwin"
    return s


def _normalize_machine(machine: str) -> str:
    m = (machine or "").strip().lower()
    if m in ("x86_64", "amd64", "x64"):
        return "x86_64"
    if m in ("aarch64", "arm64"):
        return "aarch64"
    return m


def tectonic_asset_url(system: str, machine: str) -> str:
    """Return the pinned Tectonic 0.15.0 GitHub release archive URL for (system, machine)."""
    sys_key = _normalize_system(system)
    mach_key = _normalize_machine(machine)
    asset = _TECTONIC_TARGETS.get((sys_key, mach_key))
    if not asset:
        raise ValueError(f"Unsupported platform for Tectonic {TECTONIC_VERSION}: {system}/{machine}")
    return f"{_TECTONIC_BASE_URL}/{asset}"


def _probe_ollama(base_url: str, timeout: float = 2.0) -> Tuple[bool, List[str]]:
    """Return (running, models) by querying GET {base_url}/api/tags."""
    base = ((base_url or "").strip() or ollama_mod.DEFAULT_BASE_URL).rstrip("/")
    url = f"{base}/api/tags"
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False, []
            data = json.loads(resp.read().decode("utf-8"))
        models_raw = data.get("models", [])
        names: List[str] = []
        if isinstance(models_raw, list):
            for entry in models_raw:
                if isinstance(entry, dict):
                    name = str(entry.get("name") or entry.get("model") or "").strip()
                    if name:
                        names.append(name)
        return True, names
    except Exception:
        return False, []


def status(settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Check Python, required packages, Tectonic, and Ollama status."""
    cfg = settings if isinstance(settings, dict) else settings_mod.load()
    v = sys.version_info
    py_ok = (v.major, v.minor) >= (3, 10)
    py_ver = f"{v.major}.{v.minor}.{v.micro}"

    packages = {
        "jinja2": importlib.util.find_spec("jinja2") is not None,
        "pypdf": importlib.util.find_spec("pypdf") is not None,
    }

    tec_path = latex.tectonic_bin()

    llm_cfg = cfg.get("llm") if isinstance(cfg.get("llm"), dict) else {}
    provider = str(llm_cfg.get("provider") or "").strip().lower()
    base_url = str(llm_cfg.get("base_url") or "").strip() or ollama_mod.DEFAULT_BASE_URL

    ollama_installed = bool(shutil.which("ollama") or shutil.which("ollama.exe"))
    ollama_running, ollama_models = _probe_ollama(base_url)

    return {
        "python": {"ok": py_ok, "version": py_ver},
        "packages": packages,
        "tectonic": {"ok": bool(tec_path), "path": tec_path},
        "ollama": {
            "needed": provider == "ollama",
            "installed": ollama_installed,
            "running": ollama_running,
            "models": ollama_models,
        },
        "os": _os_label(),
    }


def _extract_tectonic_bytes(archive_path: Path, is_zip: bool, target_names: Tuple[str, ...]) -> bytes:
    """Extract the tectonic executable payload from a .tar.gz or .zip archive."""
    if is_zip:
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                base = Path(info.filename).name.lower()
                if base in target_names:
                    return zf.read(info.filename)
        raise RuntimeError("tectonic executable not found in zip archive")

    with tarfile.open(archive_path, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            base = Path(member.name).name.lower()
            if base in target_names:
                extracted = tf.extractfile(member)
                if extracted is not None:
                    return extracted.read()
    raise RuntimeError("tectonic executable not found in tar.gz archive")


def install_tectonic(
    on_progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    timeout: int = 180,
) -> Path:
    """Download and extract the pinned Tectonic binary into paths.bin_dir()."""
    url = tectonic_asset_url(platform.system(), platform.machine())
    is_win = sys.platform == "win32" or url.lower().endswith(".zip")
    exe_name = "tectonic.exe" if is_win else "tectonic"

    bin_dir = paths.bin_dir()
    bin_dir.mkdir(parents=True, exist_ok=True)
    dest = bin_dir / exe_name

    fd, tmp_archive_name = tempfile.mkstemp(prefix=".tectonic_dl_", suffix=".tmp", dir=str(bin_dir))
    os.close(fd)
    archive_path = Path(tmp_archive_name)

    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "ResumeBuilder/0.1"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                raise RuntimeError(f"Failed to download Tectonic: HTTP {resp.status}")
            total_hdr = resp.headers.get("Content-Length")
            total = int(total_hdr) if total_hdr and total_hdr.isdigit() else None
            downloaded = 0
            with open(archive_path, "wb") as out_f:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out_f.write(chunk)
                    downloaded += len(chunk)
                    if on_progress is not None:
                        pct = round((downloaded / total) * 100.0, 1) if total else None
                        on_progress(
                            {
                                "status": "downloading",
                                "downloaded": downloaded,
                                "total": total,
                                "percent": pct,
                            }
                        )

        if on_progress is not None:
            on_progress({"status": "extracting"})

        payload = _extract_tectonic_bytes(
            archive_path,
            is_zip=url.lower().endswith(".zip"),
            target_names=("tectonic.exe", "tectonic"),
        )

        fd_bin, tmp_bin_name = tempfile.mkstemp(prefix=".tectonic_bin_", suffix=".tmp", dir=str(bin_dir))
        tmp_bin = Path(tmp_bin_name)
        try:
            with os.fdopen(fd_bin, "wb") as bf:
                bf.write(payload)
                bf.flush()
                os.fsync(bf.fileno())
            if os.name == "posix":
                os.chmod(tmp_bin, 0o755)
            os.replace(tmp_bin, dest)
        except Exception:
            try:
                tmp_bin.unlink()
            except OSError:
                pass
            raise

        if on_progress is not None:
            on_progress({"status": "done", "path": str(dest)})

        return dest
    finally:
        try:
            archive_path.unlink()
        except OSError:
            pass


def install_ollama() -> Dict[str, Any]:
    """Install Ollama on Windows via winget if available, or return manual instructions."""
    if sys.platform == "win32":
        winget = shutil.which("winget")
        if winget:
            cmd = [
                "winget",
                "install",
                "-e",
                "--id",
                "Ollama.Ollama",
                "--accept-source-agreements",
                "--accept-package-agreements",
            ]
            try:
                proc = subprocess.run(cmd, check=False, **latex.detached_console_kwargs())
                return {
                    "started": proc.returncode == 0,
                    "manual_command": None,
                    "url": OLLAMA_DOWNLOAD_URL,
                }
            except Exception as exc:
                logger.warning("winget Ollama install failed: %s", exc)
        return {
            "started": False,
            "manual_command": None,
            "url": OLLAMA_DOWNLOAD_URL,
        }

    if sys.platform == "darwin":
        return {
            "started": False,
            "manual_command": None,
            "url": OLLAMA_DOWNLOAD_URL,
        }

    return {
        "started": False,
        "manual_command": OLLAMA_LINUX_INSTALL_CMD,
        "url": OLLAMA_DOWNLOAD_URL,
    }
