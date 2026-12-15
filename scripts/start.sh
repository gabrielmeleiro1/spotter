#!/usr/bin/env bash
# Start Spotter (macOS/Linux): starts Ollama if it is installed and not running, then serves the app on
# http://localhost:8000. Browsers allow the microphone on localhost, so Voice works in a browser on this computer.
set -euo pipefail
cd "$(dirname "$0")/.."

PY="$HOME/.venvs/spotter/bin/python"

if command -v ollama >/dev/null && ! curl -fsS localhost:11434/api/tags >/dev/null 2>&1; then
  (ollama serve >/dev/null 2>&1 &) ; sleep 2
fi

echo; echo "  Spotter: http://localhost:8000   (Ctrl+C to stop)"; echo
exec "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
