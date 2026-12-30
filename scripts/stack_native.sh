#!/usr/bin/env bash
# The whole AGRIMATE stack without Docker, then the browser end-to-end on it.
# Equivalent evidence to CI's `docker compose up` + `node frontend/e2e/smoke.cjs` + `scripts/demo/run_demo.sh`:
#
#   bash scripts/stack_native.sh                  # build, start, run the 22-step smoke, tear down
#   bash scripts/stack_native.sh --demo           # ... and the recorded demo (17 checks) on the same stack
#   bash scripts/stack_native.sh --mobile         # smoke at 360x640 with touch emulation (instead of desktop)
#   bash scripts/stack_native.sh --no-smoke --demo
#   SKIP_BUILD=1 bash scripts/stack_native.sh     # reuse backend/dist, ml, frontend/.next from an earlier run
#   KEEP=1 bash scripts/stack_native.sh --no-smoke   # leave the stack up; stop it with --down <out dir>/stack.env
#
# What it starts (all on 127.0.0.1, one process each, logs in the out dir):
#   postgres   a fresh database on the local cluster (PG_ADMIN_URL), dropped again on exit
#   api        backend/dist (tsc build), NODE_ENV=production, demo sign-in on, migrations run first
#   ml         uvicorn main:app, offline reader (no cloud, no network)
#   web        next build (production, ports baked in; in a copy of frontend/ under out/native-build) + the standalone server
#
# Settings (environment):
#   PORT_API=4400 PORT_ML=4401 PORT_WEB=4402   host ports
#   PG_ADMIN_URL=postgres://postgres:postgres@127.0.0.1:5432/postgres   where to CREATE/DROP the database
#   DB_NAME=agm_native_<PORT_API>              the throw-away database
#   ML_PYTHON=/home/user/venv-agm/bin/python   interpreter with the ml requirements
#   E2E_PYTHON=...                             interpreter with playwright, for --demo (made on first use)
#   OUT_DIR=out/native/<timestamp>             logs, smoke output, summary.md, summary.json
#   E2E_CHROME=/usr/bin/google-chrome          use this browser instead of Playwright's (also by the demo)
#   NO_LOCK=1                                  do not take /tmp/heavy.lock (shared small machine: leave it on)
#
# Exit code: 0 only if every step that was asked for passed. Everything started here is stopped by a trap, also on
# failure or Ctrl-C; the database is dropped. This file can also be `source`d (scripts/chaos does): then nothing runs.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

PORT_API="${PORT_API:-4400}"
PORT_ML="${PORT_ML:-4401}"
PORT_WEB="${PORT_WEB:-4402}"
BIND="${BIND:-127.0.0.1}"
PG_ADMIN_URL="${PG_ADMIN_URL:-postgres://postgres:postgres@127.0.0.1:5432/postgres}"
DB_NAME="${DB_NAME:-agm_native_${PORT_API}}"
ML_PYTHON="${ML_PYTHON:-/home/user/venv-agm/bin/python}"
[ -x "$ML_PYTHON" ] || ML_PYTHON="$(command -v python3)"
DEMO_CODE="${OTP_DEMO_CODE:-246810}"
DEMO_NUMBERS="${OTP_DEMO_NUMBERS:-9999900001,9999900002}"
WEB_ORIGIN="http://localhost:${PORT_WEB}"
API_URL="http://localhost:${PORT_API}"
ML_URL="http://localhost:${PORT_ML}"

declare -A NS_PIDS=()
declare -a API_ENV=()   # extra VAR=value for the api process, e.g. TRUST_PROXY=1 (set before ns_start_api)
NS_SUMMARY_DONE=0
NS_T0=$SECONDS
NS_STATUS=()          # "name|ok|seconds|detail" lines for summary
NS_STARTED_DB=0
NS_TORN_DOWN=0

ns_log() { printf '[%s +%03ds] %s\n' "$(date +%H:%M:%S)" "$((SECONDS - NS_T0))" "$*" >&2; }
ns_die() { ns_log "ERROR: $*"; exit 1; }

ns_init_out() {
  RUN_ID="${RUN_ID:-$(date +%Y%m%d-%H%M%S)}"
  OUT_DIR="${OUT_DIR:-$ROOT/out/native/$RUN_ID}"
  mkdir -p "$OUT_DIR"
  OUT_DIR="$(cd "$OUT_DIR" && pwd)"
}

ns_need() { command -v "$1" >/dev/null 2>&1 || ns_die "$1 is needed and not on PATH"; }

ns_preflight() {
  ns_need node; ns_need npm; ns_need psql; ns_need curl
  [ -x "$ML_PYTHON" ] || ns_die "no python for the ml service (set ML_PYTHON)"
  "$ML_PYTHON" -c 'import uvicorn, fastapi' 2>/dev/null || ns_die "$ML_PYTHON lacks uvicorn/fastapi (pip install -r ml/requirements.txt)"
  [ -d "$ROOT/backend/node_modules" ] || ns_die "backend/node_modules missing (cd backend && npm ci)"
  [ -d "$ROOT/frontend/node_modules" ] || ns_die "frontend/node_modules missing (cd frontend && npm ci)"
  psql "$PG_ADMIN_URL" -qAtc 'select 1' >/dev/null 2>&1 || ns_die "cannot reach Postgres at $PG_ADMIN_URL (set PG_ADMIN_URL)"
  for p in "$PORT_API" "$PORT_ML" "$PORT_WEB"; do
    if (exec 3<>"/dev/tcp/127.0.0.1/$p") 2>/dev/null; then ns_die "port $p is already in use (set PORT_API / PORT_ML / PORT_WEB)"; fi
  done
}

# ---- database ---------------------------------------------------------------------------------------------------------
# DATABASE_URL for the throw-away database: the admin URL with the database name replaced.
ns_db_url() { printf '%s/%s' "${PG_ADMIN_URL%/*}" "$DB_NAME"; }

ns_db_create() {
  [[ "$DB_NAME" =~ ^[a-z0-9_]+$ ]] || ns_die "DB_NAME must be lowercase letters, digits, _"
  psql "$PG_ADMIN_URL" -qAtc "DROP DATABASE IF EXISTS $DB_NAME WITH (FORCE)" >/dev/null
  psql "$PG_ADMIN_URL" -qAtc "CREATE DATABASE $DB_NAME" >/dev/null
  NS_STARTED_DB=1
  ns_log "database $DB_NAME created"
}

ns_db_drop() {
  [ "$NS_STARTED_DB" = 1 ] || return 0
  psql "$PG_ADMIN_URL" -qAtc "DROP DATABASE IF EXISTS $DB_NAME WITH (FORCE)" >/dev/null 2>&1 \
    && ns_log "database $DB_NAME dropped" || ns_log "WARNING: could not drop $DB_NAME"
  NS_STARTED_DB=0
}

# ---- processes --------------------------------------------------------------------------------------------------------
# ns_spawn name logfile cmd...  -> starts in its own process group, records the pid in NS_PIDS[name]
ns_spawn() {
  local name="$1" log="$2"; shift 2
  setsid "$@" >"$log" 2>&1 &
  NS_PIDS[$name]=$!
  ns_log "started $name (pid ${NS_PIDS[$name]}) -> $log"
}

ns_stop() {  # ns_stop name [signal]
  local name="$1" sig="${2:-TERM}" pid="${NS_PIDS[$1]:-}"
  [ -n "$pid" ] || return 0
  kill "-$sig" -- "-$pid" 2>/dev/null || kill "-$sig" "$pid" 2>/dev/null || true
  for _ in $(seq 1 50); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
  if kill -0 "$pid" 2>/dev/null; then kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true; fi
  wait "$pid" 2>/dev/null || true
  unset "NS_PIDS[$name]"
}

ns_alive() { local pid="${NS_PIDS[$1]:-}"; [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; }

ns_http_ok() { curl -fsS -o /dev/null --max-time 4 "$1" 2>/dev/null; }

# ns_wait_http url name timeout_s [process]  (fails early when the process died)
ns_wait_http() {
  local url="$1" name="$2" timeout="${3:-120}" proc="${4:-}" t0=$SECONDS
  until ns_http_ok "$url"; do
    if [ -n "$proc" ] && ! ns_alive "$proc"; then ns_die "$name died before it was healthy (see $OUT_DIR/$proc.log)"; fi
    [ $((SECONDS - t0)) -lt "$timeout" ] || ns_die "$name not healthy after ${timeout}s: $url"
    sleep 0.5
  done
  ns_log "$name healthy after $((SECONDS - t0))s ($url)"
}

ns_rss_mb() {  # resident memory (MB) of a whole process group
  local pid="${NS_PIDS[$1]:-}"
  [ -n "$pid" ] || { echo "-"; return; }
  ps -o rss= -g "$pid" 2>/dev/null | awk '{s+=$1} END {printf "%.0f", s/1024}'
}

# ---- builds and services ------------------------------------------------------------------------------------------------
ns_build_backend() {
  if [ "${SKIP_BUILD:-0}" = 1 ] && [ -f "$ROOT/backend/dist/index.js" ]; then ns_log "backend: reusing dist/"; return; fi
  ns_log "backend: tsc build"
  (cd "$ROOT/backend" && npm run build --silent) >"$OUT_DIR/build-backend.log" 2>&1 || { tail -20 "$OUT_DIR/build-backend.log" >&2; ns_die "backend build failed"; }
}

ns_migrate() {
  ns_log "backend: migrations"
  (cd "$ROOT/backend" && DATABASE_URL="$(ns_db_url)" NODE_ENV=production JWT_SECRET="$JWT_SECRET" node dist/migrate.js) \
    >"$OUT_DIR/migrate.log" 2>&1 || { cat "$OUT_DIR/migrate.log" >&2; ns_die "migrations failed"; }
}

# Extra environment for the api goes in API_ENV (array of VAR=value), e.g. TRUST_PROXY=1 for a load test.
ns_start_api() {
  local log="${1:-$OUT_DIR/api.log}"
  ns_spawn api "$log" env -C "$ROOT/backend" \
    NODE_ENV=production PORT="$PORT_API" DATABASE_URL="$(ns_db_url)" JWT_SECRET="$JWT_SECRET" \
    CORS_ORIGINS="$WEB_ORIGIN" TRUST_PROXY="${TRUST_PROXY:-0}" SMS_PROVIDER=demo ALLOW_DEMO_OTP=1 \
    OTP_DEMO_NUMBERS="$DEMO_NUMBERS" OTP_DEMO_CODE="$DEMO_CODE" MIGRATE_ON_START=0 \
    ${API_ENV[@]+"${API_ENV[@]}"} node dist/index.js
  ns_wait_http "http://127.0.0.1:$PORT_API/health" api 60 api
}

ns_start_ml() {
  local port="${1:-$PORT_ML}" log="${2:-$OUT_DIR/ml.log}" name="${3:-ml}"
  ns_spawn "$name" "$log" env -C "$ROOT/ml" \
    AGRIMATE_READER=offline ORT_DISABLE_TELEMETRY=1 OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}" \
    AGRIMATE_OCR_THREADS="${AGRIMATE_OCR_THREADS:-2}" PYTHONUNBUFFERED=1 \
    CORS_ORIGINS="$WEB_ORIGIN,$ML_URL" \
    "$ML_PYTHON" -m uvicorn main:app --host "$BIND" --port "$port" --log-level info
  ns_wait_http "http://127.0.0.1:$port/health" "$name" 120 "$name"
}

# The browser-facing URLs are baked into the client bundle, so a build is only reusable on the same ports.
# The build runs in a copy of frontend/ (WEB_BUILD_DIR, default out/native-build/web-<api>-<ml>) whose node_modules is a
# hard-link copy: Turbopack refuses a node_modules that is a symlink to somewhere outside the project (a shared
# install, as in the agent worktrees), and a copy keeps the work tree itself clean.
ns_prepare_web_copy() {
  local src real
  WEB_BUILD_DIR="${WEB_BUILD_DIR:-$ROOT/out/native-build/web-$PORT_API-$PORT_ML}"
  mkdir -p "$WEB_BUILD_DIR"
  (cd "$ROOT/frontend" && tar cf - --exclude=./node_modules --exclude=./.next --exclude=./e2e --exclude=./tsconfig.tsbuildinfo .) \
    | tar xf - -C "$WEB_BUILD_DIR"
  if [ ! -d "$WEB_BUILD_DIR/node_modules" ]; then
    real="$(readlink -f "$ROOT/frontend/node_modules")"
    cp -al "$real" "$WEB_BUILD_DIR/node_modules" 2>/dev/null || cp -a "$real" "$WEB_BUILD_DIR/node_modules"
  fi
}

ns_build_web() {
  local want="api=$API_URL ml=$ML_URL"
  WEB_BUILD_DIR="${WEB_BUILD_DIR:-$ROOT/out/native-build/web-$PORT_API-$PORT_ML}"
  local stamp="$WEB_BUILD_DIR/.next/native-build-stamp"
  if [ "${SKIP_BUILD:-0}" = 1 ] && [ -f "$WEB_BUILD_DIR/.next/standalone/server.js" ] && [ "$(cat "$stamp" 2>/dev/null)" = "$want" ]; then
    ns_log "web: reusing $WEB_BUILD_DIR ($want)"; return
  fi
  ns_log "web: next build ($want) in $WEB_BUILD_DIR"
  ns_prepare_web_copy
  (cd "$WEB_BUILD_DIR" && NEXT_TELEMETRY_DISABLED=1 NEXT_PUBLIC_API_URL="$API_URL" NEXT_PUBLIC_ML_URL="$ML_URL" \
      ./node_modules/.bin/next build) >"$OUT_DIR/build-web.log" 2>&1 || { tail -30 "$OUT_DIR/build-web.log" >&2; ns_die "web build failed"; }
  printf '%s' "$want" >"$stamp"
}

ns_start_web() {
  local b="$WEB_BUILD_DIR" sa="$WEB_BUILD_DIR/.next/standalone"
  # The standalone server (what the Docker image runs) needs the static files and public/ next to it.
  mkdir -p "$sa/.next"
  rm -rf "$sa/.next/static" "$sa/public"
  cp -a "$b/.next/static" "$sa/.next/static"
  [ -d "$b/public" ] && cp -a "$b/public" "$sa/public"
  ns_spawn web "$OUT_DIR/web.log" env -C "$sa" NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 \
    PORT="$PORT_WEB" HOSTNAME="$BIND" NEXT_PUBLIC_API_URL="$API_URL" NEXT_PUBLIC_ML_URL="$ML_URL" node server.js
  ns_wait_http "http://127.0.0.1:$PORT_WEB/" web 60 web
}

ns_new_jwt_secret() { JWT_SECRET="${JWT_SECRET:-$(node -e "process.stdout.write(require('crypto').randomBytes(32).toString('hex'))")}"; export JWT_SECRET; }

# Everything: db, build, migrate, api, ml, web. Fills NS_STATUS with timings.
ns_up() {
  local t
  ns_init_out
  ns_preflight
  ns_new_jwt_secret
  t=$SECONDS; ns_db_create; ns_record db_create 1 $((SECONDS - t)) "$DB_NAME"
  t=$SECONDS; ns_build_backend; ns_record build_backend 1 $((SECONDS - t)) "tsc"
  t=$SECONDS; ns_migrate; ns_record migrate 1 $((SECONDS - t)) "$(grep -c . "$OUT_DIR/migrate.log" || true) log lines"
  t=$SECONDS; ns_start_api; ns_record start_api 1 $((SECONDS - t)) ":$PORT_API"
  t=$SECONDS; ns_start_ml; ns_record start_ml 1 $((SECONDS - t)) ":$PORT_ML"
  t=$SECONDS; ns_build_web; ns_record build_web 1 $((SECONDS - t)) "next build"
  t=$SECONDS; ns_start_web; ns_record start_web 1 $((SECONDS - t)) ":$PORT_WEB"
  ns_save_state
}

ns_record() { NS_STATUS+=("$1|$2|$3|$4"); }

# stack.env: what another process (scripts/chaos/svc.sh, --down) needs to find and control this stack.
# It holds the throw-away JWT secret of a throw-away database; the out/ directory is not tracked by git.
ns_save_state() {
  ( umask 077
    {
      echo "OUT_DIR='$OUT_DIR'"; echo "DB_NAME='$DB_NAME'"; echo "PG_ADMIN_URL='$PG_ADMIN_URL'"; echo "JWT_SECRET='${JWT_SECRET:-}'"
      echo "PORT_API='$PORT_API'"; echo "PORT_ML='$PORT_ML'"; echo "PORT_WEB='$PORT_WEB'"; echo "WEB_BUILD_DIR='${WEB_BUILD_DIR:-}'"
      for k in "${!NS_PIDS[@]}"; do echo "PID_$k=${NS_PIDS[$k]}"; done
    } >"$OUT_DIR/stack.env" )
}

# Read stack.env back (after another process started or stopped a service): NS_PIDS follows the file.
ns_load_state() {
  local f="${1:-$OUT_DIR/stack.env}" line k
  NS_PIDS=()
  while IFS= read -r line; do
    case "$line" in
      PID_*=*) k="${line#PID_}"; NS_PIDS[${k%%=*}]="${k#*=}" ;;
      OUT_DIR=*|DB_NAME=*|JWT_SECRET=*|WEB_BUILD_DIR=*) eval "$line" ;;
    esac
  done <"$f"
  export JWT_SECRET
}

ns_down() {
  [ "$NS_TORN_DOWN" = 1 ] && return 0
  NS_TORN_DOWN=1
  trap - EXIT INT TERM
  for name in $(printf '%s\n' "${!NS_PIDS[@]}"); do ns_stop "$name"; done
  ns_db_drop
}

# ---- browser runs -----------------------------------------------------------------------------------------------------
ns_run_smoke() {  # ns_run_smoke [mobile]
  local mobile="${1:-}" tag="smoke" t=$SECONDS rc=0
  [ -n "$mobile" ] && tag="smoke-mobile"
  # playwright for node: a local install, or the global one (NODE_PATH).
  local np="${NODE_PATH:-}"
  [ -d "$ROOT/frontend/node_modules/playwright" ] && np="$ROOT/frontend/node_modules:$np"
  mkdir -p "$OUT_DIR/$tag"
  ns_log "$tag: node frontend/e2e/smoke.cjs"
  set +e
  BASE_URL="http://localhost:$PORT_WEB" API_URL="$API_URL" NODE_PATH="$np" E2E_OUT="$OUT_DIR/$tag" \
    E2E_MOBILE="$([ -n "$mobile" ] && echo 1 || echo 0)" \
    node "$ROOT/frontend/e2e/smoke.cjs" 2>&1 | tee "$OUT_DIR/$tag.log" >&2
  rc="${PIPESTATUS[0]}"
  set -e
  local ok total
  ok=$(grep -c '^ok ' "$OUT_DIR/$tag.log" || true); total=$((ok + $(grep -c '^not ok ' "$OUT_DIR/$tag.log" || true)))
  if [ "$rc" = 0 ] && [ "$ok" = 22 ]; then ns_record "$tag" 1 $((SECONDS - t)) "$ok/22 steps"
  else ns_record "$tag" 0 $((SECONDS - t)) "$ok/22 steps, exit $rc (traces and screenshots: $OUT_DIR/$tag)"; fi
  [ "$rc" = 0 ] && [ "$ok" = 21 ]
}

# A python that has playwright: E2E_PYTHON, the ml venv, the shared /home/user/venv-e2e, or .venv-demo (made on first use).
ns_demo_python() {
  local c
  for c in "${E2E_PYTHON:-}" "$ML_PYTHON" /home/user/venv-e2e/bin/python "$ROOT/.venv-demo/bin/python"; do
    [ -n "$c" ] && [ -x "$c" ] && "$c" -c 'import playwright' 2>/dev/null && { echo "$c"; return; }
  done
  ns_log "demo: making .venv-demo with playwright (needs network once)"
  python3 -m venv "$ROOT/.venv-demo" && "$ROOT/.venv-demo/bin/pip" install -q playwright \
    && { [ -n "${E2E_CHROME:-}" ] || "$ROOT/.venv-demo/bin/python" -m playwright install chromium; } || ns_die "could not set up playwright for the demo"
  echo "$ROOT/.venv-demo/bin/python"
}

ns_run_demo() {  # ns_run_demo [run-number]
  local n="${1:-1}" t=$SECONDS rc=0 py
  py="$(ns_demo_python)"
  mkdir -p "$OUT_DIR/demo/run-$n"
  ns_log "demo run $n: scripts/demo/soil_demo.py"
  set +e
  (cd "$ROOT" && "$py" scripts/demo/soil_demo.py --web "http://localhost:$PORT_WEB" --api "$API_URL" --ml "$ML_URL" \
      --video "$OUT_DIR/demo/run-$n" --shots "$OUT_DIR/demo/shots-$n" --out "$OUT_DIR/demo/run-$n/run.json") \
    2>&1 | tee "$OUT_DIR/demo-$n.log" >&2
  rc="${PIPESTATUS[0]}"
  set -e
  local ok total
  ok=$(grep -c '^ok ' "$OUT_DIR/demo-$n.log" || true); total=$((ok + $(grep -c '^FAIL ' "$OUT_DIR/demo-$n.log" || true)))
  if [ "$rc" = 0 ]; then ns_record "demo-$n" 1 $((SECONDS - t)) "$ok/$total checks"
  else ns_record "demo-$n" 0 $((SECONDS - t)) "$ok/$total checks, exit $rc"; fi
  [ "$rc" = 0 ]
}

# Each demo run starts from an empty database, as run_demo.sh does with `docker compose down -v`.
ns_reset_db_and_api() {
  ns_stop api
  ns_db_create
  ns_migrate
  ns_start_api
  ns_save_state
}

# ---- report -----------------------------------------------------------------------------------------------------------
ns_summary() {
  local rc="$1" f="$OUT_DIR/summary.md" j="$OUT_DIR/summary.json" line name ok secs detail
  {
    echo "# Native stack run $RUN_ID"
    echo
    echo "Ports api/ml/web: $PORT_API/$PORT_ML/$PORT_WEB, database $DB_NAME, $(date -u +%FT%TZ), total $((SECONDS - NS_T0)) s, exit $rc"
    echo
    echo "| step | result | seconds | detail |"
    echo "|---|---|---|---|"
    for line in ${NS_STATUS[@]+"${NS_STATUS[@]}"}; do
      IFS='|' read -r name ok secs detail <<<"$line"
      echo "| $name | $([ "$ok" = 1 ] && echo pass || echo FAIL) | $secs | $detail |"
    done
    echo
    echo "Resident memory at the end (MB): ${NS_MEM:-n/a}"
  } >"$f"
  {
    printf '{"run":"%s","exit":%s,"seconds":%s,"steps":[' "$RUN_ID" "$rc" "$((SECONDS - NS_T0))"
    local first=1
    for line in ${NS_STATUS[@]+"${NS_STATUS[@]}"}; do
      IFS='|' read -r name ok secs detail <<<"$line"
      [ "$first" = 1 ] || printf ','; first=0
      printf '{"name":"%s","ok":%s,"seconds":%s,"detail":"%s"}' "$name" "$([ "$ok" = 1 ] && echo true || echo false)" "$secs" "${detail//\"/\'}"
    done
    echo ']}'
  } >"$j"
  NS_SUMMARY_DONE=1
  cat "$f" >&2
}

ns_mem_snapshot() {
  NS_MEM="api $(ns_rss_mb api), ml $(ns_rss_mb ml), web $(ns_rss_mb web)"
}

ns_on_exit() {
  local rc=$?
  trap - EXIT
  set +e
  if [ "$NS_SUMMARY_DONE" = 0 ] && [ -n "${OUT_DIR:-}" ]; then ns_mem_snapshot; NS_STATUS+=("aborted|0|$((SECONDS - NS_T0))|stopped before the end (exit $rc)"); ns_summary "$rc"; fi
  [ "${KEEP:-0}" = 1 ] && [ "$rc" = 0 ] || ns_down
  exit "$rc"
}

# ---- main -------------------------------------------------------------------------------------------------------------
main() {
  local do_smoke=1 do_demo=0 mobile="" down_file="" orig=("$@")
  while [ $# -gt 0 ]; do
    case "$1" in
      --no-smoke) do_smoke=0 ;;
      --demo) do_demo=1 ;;
      --mobile) mobile=1 ;;
      --down) down_file="${2:?--down needs the stack.env of a KEEP=1 run}"; shift ;;
      -h|--help) sed -n '2,32p' "${BASH_SOURCE[0]}"; exit 0 ;;
      *) ns_die "unknown option $1 (see --help)" ;;
    esac
    shift
  done

  if [ -n "$down_file" ]; then
    # shellcheck disable=SC1090
    . "$down_file"
    for v in $(compgen -A variable | grep '^PID_' || true); do kill -TERM -- "-${!v}" 2>/dev/null || kill -TERM "${!v}" 2>/dev/null || true; done
    sleep 1
    psql "$PG_ADMIN_URL" -qAtc "DROP DATABASE IF EXISTS $DB_NAME WITH (FORCE)" >/dev/null && echo "stopped; database $DB_NAME dropped"
    exit 0
  fi

  # One heavy job at a time on this shared machine.
  if [ -z "${HEAVY_LOCK_HELD:-}" ] && [ "${NO_LOCK:-0}" != 1 ] && command -v flock >/dev/null; then
    ns_log "waiting for /tmp/heavy.lock"
    export HEAVY_LOCK_HELD=1
    exec flock --close /tmp/heavy.lock bash "${BASH_SOURCE[0]}" "${orig[@]}"
  fi

  trap ns_on_exit EXIT
  trap 'ns_log "interrupted"; exit 130' INT TERM

  ns_up

  local failed=0
  if [ "$do_smoke" = 1 ]; then ns_run_smoke "$mobile" || failed=1; fi
  if [ "$do_demo" = 1 ]; then
    local runs="${RUNS:-1}" i
    for i in $(seq 1 "$runs"); do
      if [ "$i" -gt 1 ] || [ "$do_smoke" = 1 ]; then ns_reset_db_and_api; fi
      ns_run_demo "$i" || failed=1
    done
  fi
  ns_mem_snapshot
  ns_summary "$failed"
  if [ "${KEEP:-0}" = 1 ]; then
    ns_log "KEEP=1: stack left running: web $WEB_ORIGIN, api $API_URL, ml $ML_URL. Stop it: bash scripts/stack_native.sh --down $OUT_DIR/stack.env"
  fi
  exit "$failed"
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
