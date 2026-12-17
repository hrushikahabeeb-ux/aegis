#!/usr/bin/env bash
# Run the AegisCI backend (:8000) and dashboard (:5173) together. Ctrl+C stops both.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [ ! -x "$ROOT/backend/.venv/bin/uvicorn" ] || [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "Dependencies missing. Run: make setup"
  exit 1
fi

cleanup() {
  trap - INT TERM EXIT
  kill 0 2>/dev/null || true
}
trap cleanup INT TERM EXIT

(cd "$ROOT/backend" && .venv/bin/uvicorn app.main:app --reload --port 8000) &
(cd "$ROOT/frontend" && npm run dev -- --port 5173) &

sleep 3
echo
echo "  Dashboard : http://localhost:5173   (switch Simulated -> Live in the top bar)"
echo "  API docs  : http://localhost:8000/docs"
echo "  Health    : http://localhost:8000/health"
echo
wait
