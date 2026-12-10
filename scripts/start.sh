#!/usr/bin/env bash
# Start Spotter (macOS/Linux): starts Ollama if it is not running, shares port 8000 over Tailscale HTTPS
# when Tailscale is installed (phones need HTTPS for the microphone), then runs the API.
set -euo pipefail
cd "$(dirname "$0")/.."

PY="$HOME/.venvs/spotter/bin/python"

if command -v ollama >/dev/null && ! curl -fsS localhost:11434/api/tags >/dev/null 2>&1; then
  (ollama serve >/dev/null 2>&1 &) ; sleep 2
fi

URL="http://localhost:8000"
if command -v tailscale >/dev/null && tailscale serve --bg --https=443 8000 >/dev/null; then
  URL="https://$(tailscale status --json | python3 -c 'import json,sys;print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
fi

# Listen on localhost only: Tailscale serve forwards phone traffic to it, so the API is not open on the LAN.
echo; echo "  Spotter: http://localhost:8000   phone: $URL"; echo
exec "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
