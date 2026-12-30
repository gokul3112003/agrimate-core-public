#!/usr/bin/env bash
# One command for the hackathon demo: start the whole app (database, API, offline card reader,
# web app) on this machine, play the soil-card story in Chromium at phone width with every
# outside request blocked, record it, then stop the stack. Each run starts from an empty database.
#
#   bash scripts/demo/run_demo.sh            # 1 recorded run -> out/demo/run-1, out/shots/run-1
#   RUNS=5 bash scripts/demo/run_demo.sh     # gate run (5/5 must pass)
#   KEEP=1 bash scripts/demo/run_demo.sh     # leave the last stack up for a live demo
#   BUILD=0 bash scripts/demo/run_demo.sh    # no rebuild: use the images already built (no internet)
#
# Optional: AGRIMATE_WEB_PORT / AGRIMATE_API_PORT / AGRIMATE_ML_PORT (default 3001 / 3000 / 8000;
# the web image bakes the API and reader URLs in, so build again after changing a port),
# AGRIMATE_PROJECT (compose project, default agrimate-demo: the demo never touches another
# project's containers or volumes), COMPOSE_EXTRA="-f other.yml". Needs Docker with compose v2
# and python3; Playwright + Chromium go into .venv-demo on first use (network needed once), or
# set PYTHON to an interpreter that already has Playwright.
#
# No Docker daemon (a sandbox, a laptop without Docker)?  NATIVE=1 bash scripts/demo/run_demo.sh
# starts postgres (a throw-away database on the local cluster), the API, the offline reader and the web
# app as plain processes (scripts/stack_native.sh), runs the same soil_demo.py, then stops everything.
# RUNS, KEEP and the ports PORT_API / PORT_ML / PORT_WEB (default 4400 / 4401 / 4402) work there too;
# output goes to out/native/<time>/demo. See docs/e2e/README.md.
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ "${NATIVE:-0}" = 1 ]; then
  exec bash scripts/stack_native.sh --no-smoke --demo
fi
RUNS="${RUNS:-1}"
export AGRIMATE_WEB_PORT="${AGRIMATE_WEB_PORT:-3001}" AGRIMATE_API_PORT="${AGRIMATE_API_PORT:-3000}" \
  AGRIMATE_ML_PORT="${AGRIMATE_ML_PORT:-8000}"
# Spelled out (not left to compose's nested defaults) so older compose v2 builds agree.
export CORS_ORIGINS="${CORS_ORIGINS:-http://localhost:$AGRIMATE_WEB_PORT}" \
  ML_CORS_ORIGINS="${ML_CORS_ORIGINS:-http://localhost:$AGRIMATE_WEB_PORT,http://localhost:$AGRIMATE_ML_PORT}" \
  NEXT_PUBLIC_API_URL="${NEXT_PUBLIC_API_URL:-http://localhost:$AGRIMATE_API_PORT}" \
  NEXT_PUBLIC_ML_URL="${NEXT_PUBLIC_ML_URL:-http://localhost:$AGRIMATE_ML_PORT}"
PROJECT="${AGRIMATE_PROJECT:-agrimate-demo}"
# shellcheck disable=SC2086
COMPOSE=(docker compose -p "$PROJECT" -f docker-compose.yml ${COMPOSE_EXTRA:-})

PY="${PYTHON:-python3}"
if ! "$PY" -c 'import playwright' 2>/dev/null; then
  if [ ! -x .venv-demo/bin/python ]; then
    python3 -m venv .venv-demo
    .venv-demo/bin/pip install -q playwright
    .venv-demo/bin/python -m playwright install chromium
  fi
  PY=.venv-demo/bin/python
fi

down() { "${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true; }
trap '[ "${KEEP:-0}" = 1 ] || down' EXIT
mkdir -p out/demo
pass=0
for i in $(seq 1 "$RUNS"); do
  down  # empty database for every run
  if [ "$i" = 1 ] && [ "${BUILD:-1}" = 1 ]; then "${COMPOSE[@]}" up --build -d --wait
  else "${COMPOSE[@]}" up --no-build -d --wait; fi
  echo "== run $i/$RUNS"
  if "$PY" scripts/demo/soil_demo.py --web "http://localhost:$AGRIMATE_WEB_PORT" \
      --api "http://localhost:$AGRIMATE_API_PORT" --ml "http://localhost:$AGRIMATE_ML_PORT" \
      --video "out/demo/run-$i" --shots "out/shots/run-$i" --out "out/demo/run-$i/run.json"; then
    pass=$((pass + 1))
  else
    mkdir -p "out/demo/run-$i" && "${COMPOSE[@]}" logs --no-color --timestamps > "out/demo/run-$i/compose.log" 2>&1 || true
  fi
done

"$PY" - "$RUNS" <<'PYEOF'
import json, sys
from pathlib import Path
runs = [json.loads(Path(f"out/demo/run-{i}/run.json").read_text())
        for i in range(1, int(sys.argv[1]) + 1) if Path(f"out/demo/run-{i}/run.json").exists()]
ok = [r for r in runs if r.get("passed")]
summary = {
    "runs": int(sys.argv[1]), "passed": len(ok),
    "blocked_requests": sum(len(r["blocked_requests"]) for r in runs),
    "seconds_per_run": [r["seconds_total"] for r in runs],
    "reader_total_ms": [r["numbers"]["reader_total_ms"] for r in ok],
    "plan_wall_ms": [r["wall_ms"] for r in ok],
    "synthetic_cards": True,
}
Path("out/demo/summary.json").write_text(json.dumps(summary, indent=2) + "\n")
print(f"\n{summary['passed']}/{summary['runs']} runs passed, {summary['blocked_requests']} requests blocked")
PYEOF
[ "$pass" = "$RUNS" ] && [ "${KEEP:-0}" = 1 ] && echo "App: http://localhost:$AGRIMATE_WEB_PORT/soil-report"
[ "$pass" = "$RUNS" ]
