#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="$APP_DIR/.venv/bin/python"

if [ ! -x "$VENV_PYTHON" ]; then
    echo "Error: Virtual environment not found at $APP_DIR/.venv" >&2
    echo "Please run ./install.sh first." >&2
    exit 1
fi

PORT="$("$VENV_PYTHON" -c "from resume_builder import settings; print(settings.port())")"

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

open_browser() {
    local url="http://localhost:$PORT"
    if command -v xdg-open >/dev/null 2>&1; then
        xdg-open "$url" >/dev/null 2>&1 &
    else
        echo "Open in your browser: $url"
    fi
}

if check_health; then
    echo "Resume Builder is already running at http://localhost:$PORT"
    open_browser
    exit 0
fi

LOG_DIR="$("$VENV_PYTHON" -c "from resume_builder import paths; d = paths.log_dir(); d.mkdir(parents=True, exist_ok=True); print(d)")"
cd "$APP_DIR"
RB_PORT="$PORT" nohup "$VENV_PYTHON" -m resume_builder serve > "$LOG_DIR/server.log" 2>&1 &

READY=0
for _ in $(seq 1 60); do
    if check_health; then
        READY=1
        break
    fi
    sleep 0.5
done

if [ "$READY" -ne 1 ]; then
    echo "Error: Resume Builder failed to start on port $PORT within 30 seconds." >&2
    echo "Check logs at: $LOG_DIR/server.log" >&2
    exit 1
fi

echo "Resume Builder started at http://localhost:$PORT"
open_browser
