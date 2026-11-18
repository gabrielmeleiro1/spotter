#!/usr/bin/env bash
# Start Spotter (macOS/Linux) and share it over Tailscale HTTPS.  Usage: scripts/start.sh [port]
set -euo pipefail
PORT="${1:-8000}"
cd "$(dirname "$0")/.."
VENV="${SPOTTER_VENV:-$HOME/.venvs/spotter}"
PY="$VENV/bin/python"
[ -x "$PY" ] || { echo "No venv at $VENV (uv venv --python 3.12 $VENV && uv pip install --python $PY -r requirements.txt)"; exit 1; }

if command -v ollama >/dev/null && ! curl -fsS localhost:11434/api/tags >/dev/null 2>&1; then
  (ollama serve >/dev/null 2>&1 &) ; sleep 2
fi

URL="http://localhost:$PORT"
if command -v tailscale >/dev/null && tailscale serve --bg --https=443 "$PORT" >/dev/null; then
  URL="https://$(tailscale status --json | python3 -c 'import json,sys;print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
fi
echo; echo "  Spotter: http://localhost:$PORT   phone: $URL"; echo
exec "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port "$PORT"
