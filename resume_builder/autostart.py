"""Render and write OS autostart entries for Resume Builder."""

from __future__ import annotations

import argparse
import ntpath
import sys
from pathlib import Path
from typing import List, Optional


def _escape_exec_arg(value: str) -> str:
    """Escape a path for a double-quoted ExecStart/Exec argument."""
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")


def _escape_systemd_unquoted(value: str) -> str:
    """Escape specifiers in an unquoted systemd directive value."""
    return value.replace("%", "%%")


def render_systemd_unit(app_dir: str, venv_python: str, port: int) -> str:
    """Render the systemd user service unit file content."""
    work_dir = _escape_systemd_unquoted(app_dir)
    exec_python = _escape_exec_arg(venv_python)
    return (
        "[Unit]\n"
        "Description=Resume Builder Local Server\n"
        "After=network.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={work_dir}\n"
        "Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin\n"
        f"Environment=RB_PORT={int(port)}\n"
        f'ExecStart="{exec_python}" -m resume_builder serve\n'
        "Restart=on-failure\n"
        "RestartSec=3\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def render_desktop_entry(app_dir: str, venv_python: str, port: int) -> str:
    """Render an XDG autostart .desktop entry."""
    exec_python = _escape_exec_arg(venv_python)
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Resume Builder\n"
        "Comment=Localhost resume builder and ATS tailor\n"
        f"Path={app_dir}\n"
        f'Exec=env RB_PORT={int(port)} "{exec_python}" -m resume_builder serve\n'
        "Terminal=false\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def render_startup_vbs(app_dir: str) -> str:
    """Render a hidden Windows Startup VBScript launcher."""
    is_drive_root = len(app_dir) == 3 and app_dir[1] == ":" and app_dir[2] in ("\\", "/")
    clean_dir = app_dir if is_drive_root else app_dir.rstrip("\\/")
    pythonw = ntpath.join(clean_dir, ".venv", "Scripts", "pythonw.exe")
    esc_dir = clean_dir.replace('"', '""')
    esc_pythonw = pythonw.replace('"', '""')
    return (
        'Set WshShell = CreateObject("WScript.Shell")\n'
        f'WshShell.CurrentDirectory = "{esc_dir}"\n'
        f'WshShell.Run """{esc_pythonw}"" -m resume_builder serve", 0, False\n'
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m resume_builder.autostart",
        description="Render and write autostart configuration files.",
    )
    parser.add_argument("target", choices=("systemd", "desktop", "vbs"))
    parser.add_argument("dest_file", help="Destination file path.")
    parser.add_argument("app_dir", help="Application root directory.")
    parser.add_argument("venv_python", nargs="?", default="", help="Virtualenv Python path.")
    parser.add_argument("port", nargs="?", default="2006", help="Server port.")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Parse CLI arguments and write the rendered autostart file."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.target == "vbs":
        content = render_startup_vbs(args.app_dir)
    else:
        if not args.venv_python:
            parser.error(f"{args.target} requires venv_python")
        try:
            port = int(args.port)
        except ValueError:
            parser.error(f"invalid port: {args.port!r}")
        if args.target == "systemd":
            content = render_systemd_unit(args.app_dir, args.venv_python, port)
        else:
            content = render_desktop_entry(args.app_dir, args.venv_python, port)

    dest = Path(args.dest_file)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
