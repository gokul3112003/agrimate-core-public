#!/bin/sh
# Container entrypoint for the API (and for one-off jobs such as `node dist/migrate.js`).
#
# 1. Secrets. Production needs a real JWT_SECRET (the API refuses to start without one, so a
#    missing secret is a failed deploy, not a weak one). The old behaviour, a random secret per
#    container, silently logs every user out on each restart and breaks sign-in as soon as two
#    instances run, so it is now opt-in: AGRIMATE_EPHEMERAL_JWT_SECRET=1 (docker-compose.yml sets
#    it for the demo stack; docker-compose.prod.yml and Cloud Run do not).
# 2. Signals. node is started as a child of this shell and the shell forwards SIGTERM/SIGINT to
#    it. A process that is PID 1 in a container ignores signals it has no handler for, so without
#    this `docker stop` and Cloud Run (SIGTERM, then SIGKILL 10 s later) would wait for the kill.
#    With it, node exits at once (or drains, if the server has a SIGTERM handler).
set -eu

if [ -z "${JWT_SECRET:-}" ] && [ "${AGRIMATE_EPHEMERAL_JWT_SECRET:-0}" = "1" ]; then
    JWT_SECRET=$(node -e "process.stdout.write(require('crypto').randomBytes(32).toString('hex'))")
    export JWT_SECRET
    echo "[demo] JWT_SECRET not set: generated a random one for this run (AGRIMATE_EPHEMERAL_JWT_SECRET=1)"
fi

# A shell gives a background command /dev/null as input, so the real one is passed on through fd 3:
# `... | docker compose run -T api node dist/afterRestore.js` reads it.
exec 3<&0
"$@" <&3 3<&- &
child=$!
exec 3<&-
trap 'kill -TERM "$child" 2>/dev/null || true' TERM
trap 'kill -INT "$child" 2>/dev/null || true' INT

status=0
# `wait` returns early (status > 128) when a trapped signal arrives, so loop until the child is gone.
while kill -0 "$child" 2>/dev/null; do
    wait "$child" && status=0 || status=$?
done
exit "$status"
