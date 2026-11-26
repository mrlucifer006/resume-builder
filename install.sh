#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$APP_DIR/.venv"
VENV_PYTHON="$VENV_DIR/bin/python"

NO_AUTOSTART=0
NO_OPEN=0
PORT="${RB_PORT:-2006}"

usage() {
    cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Install Resume Builder into a local .venv and optionally register autostart.

Options:
  --no-autostart    Skip registering systemd user service / XDG autostart
  --no-open         Do not open the browser after starting
  --port N          Port for the local server (default: 2006)
  -h, --help        Show this help message
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --no-autostart)
            NO_AUTOSTART=1
            shift
            ;;
        --no-open)
            NO_OPEN=1
            shift
            ;;
        --port)
            if [ "$#" -lt 2 ]; then
                echo "Error: --port requires a port number." >&2
                exit 1
            fi
            PORT="$2"
            shift 2
            ;;
        --port=*)
            PORT="${1#*=}"
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Error: Unknown option: $1" >&2
            usage >&2
            exit 1
            ;;
    esac
done

case "$PORT" in
    ''|*[!0-9]*)
        echo "Error: Invalid port '$PORT'. Must be an integer between 1 and 65535." >&2
        exit 1
        ;;
esac
if [ "$PORT" -lt 1 ] || [ "$PORT" -gt 65535 ]; then
    echo "Error: Invalid port '$PORT'. Must be between 1 and 65535." >&2
    exit 1
fi

has_python310() {
    command -v python3 >/dev/null 2>&1 &&
        python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1
}

if ! has_python310; then
    echo "Python 3.10 or newer is required."
    INSTALL_CMD=""
    if command -v apt-get >/dev/null 2>&1; then
        INSTALL_CMD="sudo apt-get update && sudo apt-get install -y python3 python3-venv"
    elif command -v dnf >/dev/null 2>&1; then
        INSTALL_CMD="sudo dnf install -y python3"
    elif command -v pacman >/dev/null 2>&1; then
        INSTALL_CMD="sudo pacman -S --noconfirm python"
    fi

    if [ -n "$INSTALL_CMD" ]; then
        echo "Suggested install command:"
        echo "  $INSTALL_CMD"
        printf "Run this command now? [y/N] "
        read -r REPLY || REPLY=""
        case "$REPLY" in
            [yY]|[yY][eE][sS])
                bash -c "$INSTALL_CMD"
                ;;
            *)
                echo "Aborted. Please install Python 3.10+ and re-run install.sh." >&2
                exit 1
                ;;
        esac
    else
        echo "Could not detect apt, dnf, or pacman. Please install Python 3.10+ and re-run install.sh." >&2
        exit 1
    fi

    if ! has_python310; then
        echo "Error: Python 3.10+ is still not available after installation." >&2
        exit 1
    fi
fi

echo "Setting up virtual environment in $VENV_DIR..."
if python3 -m venv "$VENV_DIR" >/dev/null 2>&1 && "$VENV_PYTHON" -m pip --version >/dev/null 2>&1; then
    "$VENV_PYTHON" -m pip install -r "$APP_DIR/requirements.txt"
else
    rm -rf "$VENV_DIR"
    if ! python3 -m venv --without-pip "$VENV_DIR" >/dev/null 2>&1; then
        echo "Error: Failed to create virtual environment." >&2
        echo "On Debian/Ubuntu, install python3-venv: sudo apt install python3-venv" >&2
        exit 1
    fi
    if ! python3 -c "import sys, urllib.request; urllib.request.urlretrieve('https://bootstrap.pypa.io/pip/pip.pyz', sys.argv[1])" "$VENV_DIR/pip.pyz"; then
        echo "Error: Failed to download pip.pyz to bootstrap pip." >&2
        echo "On Debian/Ubuntu, install python3-venv: sudo apt install python3-venv" >&2
        exit 1
    fi
    if ! "$VENV_PYTHON" "$VENV_DIR/pip.pyz" install -r "$APP_DIR/requirements.txt"; then
        echo "Error: Failed to install packages from requirements.txt." >&2
        echo "On Debian/Ubuntu, you can also try: sudo apt install python3-venv" >&2
        exit 1
    fi
fi

if [ "$NO_AUTOSTART" -eq 0 ]; then
    if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
        UNIT_DIR="$HOME/.config/systemd/user"
        UNIT_FILE="$UNIT_DIR/resume-builder.service"
        PYTHONPATH="$APP_DIR" "$VENV_PYTHON" -m resume_builder.autostart systemd "$UNIT_FILE" "$APP_DIR" "$VENV_PYTHON" "$PORT"
        systemctl --user daemon-reload
        systemctl --user enable resume-builder.service
        systemctl --user restart resume-builder.service
        echo "Registered and started systemd user service: $UNIT_FILE"
    else
        AUTOSTART_DIR="$HOME/.config/autostart"
        DESKTOP_FILE="$AUTOSTART_DIR/resume-builder.desktop"
        PYTHONPATH="$APP_DIR" "$VENV_PYTHON" -m resume_builder.autostart desktop "$DESKTOP_FILE" "$APP_DIR" "$VENV_PYTHON" "$PORT"
        echo "Registered XDG autostart entry: $DESKTOP_FILE"
    fi
fi

check_health() {
    "$VENV_PYTHON" - "$PORT" <<'PY'
import json, sys, urllib.request
port = sys.argv[1]
try:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as resp:
        if resp.status != 200:
            sys.exit(1)
        data = json.loads(resp.read().decode("utf-8"))
    sys.exit(0 if isinstance(data, dict) and data.get("app") == "resume-builder" else 1)
except Exception:
    sys.exit(1)
PY
}

if ! check_health; then
    LOG_DIR="$("$VENV_PYTHON" -c "from resume_builder import paths; d = paths.log_dir(); d.mkdir(parents=True, exist_ok=True); print(d)")"
    cd "$APP_DIR"
    RB_PORT="$PORT" nohup "$VENV_PYTHON" -m resume_builder serve > "$LOG_DIR/server.log" 2>&1 &
fi

READY=0
for _ in $(seq 1 60); do
    if check_health; then
        READY=1
        break
    fi
    sleep 0.5
done

if [ "$READY" -ne 1 ]; then
    echo "Error: Resume Builder server did not respond on http://127.0.0.1:$PORT within 30 seconds." >&2
    exit 1
fi

URL="http://localhost:$PORT"
echo "Resume Builder is running at $URL"

if [ "$NO_OPEN" -eq 0 ]; then
    if command -v xdg-open >/dev/null 2>&1; then
        xdg-open "$URL" >/dev/null 2>&1 &
    fi
fi
