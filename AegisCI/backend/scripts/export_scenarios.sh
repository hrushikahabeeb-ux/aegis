#!/usr/bin/env bash
# Regenerate app/data/scenarios.json from the dashboard's src/data/scenarios.ts.
# Usage: scripts/export_scenarios.sh ../frontend   (requires Node 22.6+)
set -euo pipefail
FRONTEND_DIR="${1:?path to the frontend folder}"
BACKEND_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cp "$FRONTEND_DIR/src/data/scenarios.ts" "$TMP/scen.ts"
cat > "$TMP/export.ts" <<'TS'
import { SCENARIOS, STAGES, AGENT_STEPS, PASSING_LOGS } from './scen.ts'
console.log(JSON.stringify({ stages: STAGES, agentSteps: AGENT_STEPS, passingLogs: PASSING_LOGS, scenarios: SCENARIOS }, null, 2))
TS
(cd "$TMP" && node --experimental-strip-types export.ts) > "$BACKEND_DIR/app/data/scenarios.json"
echo "Wrote $BACKEND_DIR/app/data/scenarios.json"
