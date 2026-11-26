#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="$APP_DIR/.venv/bin/python"

if [ -n "${RB_HOME:-}" ]; then
    DATA_DIR="$RB_HOME"
else
    DATA_DIR="$HOME/.local/share/resume-builder"
fi

PORT="${RB_PORT:-}"
if [ -z "$PORT" ]; then
    if [ -x "$VENV_PYTHON" ] && [ -d "$DATA_DIR" ]; then
        PORT="$("$VENV_PYTHON" -c "from resume_builder import settings; print(settings.port())" 2>/dev/null || echo 2006)"
    elif [ -f "$DATA_DIR/settings.json" ] && command -v python3 >/dev/null 2>&1; then
        PORT="$(python3 - "$DATA_DIR/settings.json" <<'PY'
import json, sys
try:
    val = int(json.load(open(sys.argv[1], encoding="utf-8")).get("port", 2006))
    print(val if 1 <= val <= 65535 else 2006)
except Exception:
    print(2006)
PY
)"
    else
        PORT="2006"
    fi
fi

UNIT_FILE="$HOME/.config/systemd/user/resume-builder.service"
DESKTOP_FILE="$HOME/.config/autostart/resume-builder.desktop"

if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
    if [ -f "$UNIT_FILE" ] || systemctl --user list-unit-files resume-builder.service >/dev/null 2>&1; then
        systemctl --user disable --now resume-builder.service >/dev/null 2>&1 || true
    fi
    if [ -f "$UNIT_FILE" ]; then
        rm -f "$UNIT_FILE"
        systemctl --user daemon-reload >/dev/null 2>&1 || true
        echo "Removed systemd user service: $UNIT_FILE"
    fi
fi

if [ -f "$DESKTOP_FILE" ]; then
    rm -f "$DESKTOP_FILE"
    echo "Removed XDG autostart entry: $DESKTOP_FILE"
fi

PY_TOOL="python3"
if [ -x "$VENV_PYTHON" ]; then
    PY_TOOL="$VENV_PYTHON"
fi

if command -v "$PY_TOOL" >/dev/null 2>&1 || [ -x "$PY_TOOL" ]; then
    "$PY_TOOL" - "$PORT" <<'PY'
import os, signal, sys, time
from pathlib import Path

port = int(sys.argv[1])
hex_port = f"{port:04X}"
inodes = set()

for tcp_file in ("/proc/net/tcp", "/proc/net/tcp6"):
    p = Path(tcp_file)
    if not p.is_file():
        continue
    try:
        lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()[1:]
    except OSError:
        continue
    for line in lines:
        parts = line.split()
        if len(parts) < 10:
            continue
        local_addr, state, inode = parts[1], parts[3], parts[9]
        if state == "0A" and ":" in local_addr:
            addr_port = local_addr.rsplit(":", 1)[1].upper()
            if addr_port == hex_port and inode.isdigit() and inode != "0":
                inodes.add(inode)

if not inodes:
    sys.exit(0)

killed = []
for proc_dir in Path("/proc").iterdir():
    if not proc_dir.name.isdigit():
        continue
    pid = int(proc_dir.name)
    if pid == os.getpid():
        continue
    fd_dir = proc_dir / "fd"
    matched_inode = False
    try:
        for fd in fd_dir.iterdir():
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            if target.startswith("socket:[") and target.endswith("]"):
                if target[8:-1] in inodes:
                    matched_inode = True
                    break
    except OSError:
        continue
    if not matched_inode:
        continue
    try:
        cmdline = (proc_dir / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore")
    except OSError:
        cmdline = ""
    if "resume_builder" not in cmdline:
        continue
    try:
        os.kill(pid, signal.SIGTERM)
        killed.append(pid)
    except OSError:
        pass

if killed:
    deadline = time.monotonic() + 3.0
    for pid in killed:
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
                time.sleep(0.1)
            except OSError:
                break
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    print(f"Stopped Resume Builder server (PID: {', '.join(str(p) for p in killed)})")
PY
fi

if [ -d "$DATA_DIR" ]; then
    printf "Delete your saved settings and profile? [y/N] "
    read -r REPLY || REPLY=""
    case "$REPLY" in
        [yY]|[yY][eE][sS])
            rm -rf "$DATA_DIR"
            echo "Deleted data directory: $DATA_DIR"
            ;;
        *)
            echo "Kept saved settings and profile in: $DATA_DIR"
            ;;
    esac
fi

echo "Uninstall complete. Generated resumes in Documents were kept."
