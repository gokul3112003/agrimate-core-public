#!/usr/bin/env bash
# Start, stop or kill one service of a running native stack (the one in $STACK_ENV = <out dir>/stack.env).
# Used by the chaos scenarios to break things on purpose and bring them back.
#
#   svc.sh kill  api|ml|web|proxy       kill -9 the whole process group (a crash)
#   svc.sh stop  api|ml|web|proxy       SIGTERM, wait, then kill (a clean stop)
#   svc.sh start api                    api again on PORT_API with the same JWT secret and database
#   svc.sh start ml [port]              the offline reader again (default PORT_ML)
#   svc.sh start proxy <listen> <target> <control>   the fault-injection proxy (delay_proxy.cjs)
#   svc.sh pid   api|ml|web|proxy       print the pid (empty when none)
# The stack.env file is updated after every change so the runner's teardown stops what is running.
set -Eeuo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../stack_native.sh
. "$HERE/../stack_native.sh"
: "${STACK_ENV:?set STACK_ENV to the stack.env of the running stack}"
ns_load_state "$STACK_ENV"
# The stack's own ports, as recorded.
# shellcheck disable=SC1090
. <(grep -E '^(PORT_API|PORT_ML|PORT_WEB|PG_ADMIN_URL)=' "$STACK_ENV")
API_URL="http://localhost:${PORT_API}"; ML_URL="http://localhost:${PORT_ML}"; WEB_ORIGIN="http://localhost:${PORT_WEB}"
cmd="${1:?kill|stop|start|pid}"; svc="${2:?api|ml|web|proxy}"; shift 2
case "$cmd" in
  kill) [ -n "${NS_PIDS[$svc]:-}" ] || { echo "no $svc"; exit 0; }; ns_stop "$svc" KILL ;;
  stop) ns_stop "$svc" ;;
  pid) echo "${NS_PIDS[$svc]:-}"; exit 0 ;;
  start)
    case "$svc" in
      api) ns_start_api "$OUT_DIR/api.log.$(date +%s)" ;;
      ml) ns_start_ml "${1:-$PORT_ML}" "$OUT_DIR/ml.log.$(date +%s)" ml ;;
      proxy)
        ns_spawn proxy "$OUT_DIR/proxy.log" node "$HERE/delay_proxy.cjs" --listen "${1:?listen}" --target "${2:?target}" --control "${3:?control}"
        sleep 0.5 ;;
      *) echo "cannot start $svc" >&2; exit 2 ;;
    esac ;;
  *) echo "unknown command $cmd" >&2; exit 2 ;;
esac
ns_save_state_keep() {
  # Rewrite only the PID_ lines; the other lines (secrets, ports) stay as they were.
  local tmp; tmp="$(mktemp "$STACK_ENV.XXXX")"
  grep -v '^PID_' "$STACK_ENV" >"$tmp" || true
  for k in "${!NS_PIDS[@]}"; do echo "PID_$k=${NS_PIDS[$k]}" >>"$tmp"; done
  chmod 600 "$tmp"; mv "$tmp" "$STACK_ENV"
}
ns_save_state_keep
