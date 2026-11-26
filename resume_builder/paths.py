"""Cross-platform application and output directory paths."""

import os
import sys
from pathlib import Path


def data_dir() -> Path:
    """Return the per-user data directory, creating it if missing."""
    rb_home = os.environ.get("RB_HOME", "").strip()
    if rb_home:
        d = Path(rb_home).expanduser()
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "").strip()
        base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
        d = base / "ResumeBuilder"
    else:
        d = Path.home() / ".local" / "share" / "resume-builder"
    d.mkdir(parents=True, exist_ok=True)
    return d


def settings_file() -> Path:
    """Return path to settings.json."""
    return data_dir() / "settings.json"


def profile_file() -> Path:
    """Return path to profile.json."""
    return data_dir() / "profile.json"


def projects_file() -> Path:
    """Return path to projects.json."""
    return data_dir() / "projects.json"


def watch_state_file() -> Path:
    """Return path to watch_state.json."""
    return data_dir() / "watch_state.json"


def bin_dir() -> Path:
    """Return path to the local binaries directory (e.g. downloaded tectonic)."""
    return data_dir() / "bin"


def log_dir() -> Path:
    """Return path to the application logs directory."""
    return data_dir() / "logs"


def default_output_dir() -> Path:
    """Return the default output directory for generated resumes."""
    return Path.home() / "Documents" / "Resume Builder"
