#!/usr/bin/env bash
# Attack the running app with ZAP (https://www.zaproxy.org): the website, the card reader, and the API signed in.
# Fails on every alert that scripts/dast/accepted.json does not explain, and on every server error it causes.
#
#   TRUST_PROXY=1 docker compose up -d --build --wait && scripts/dast/run.sh
#
# TRUST_PROXY=1 because the scan names many callers in X-Forwarded-For; as one caller it would only meet the rate limit.
# Only for a server in demo mode: the scan fills the demo account with listings and orders, and refuses any other.
#   WEB, API, ML       addresses, http://localhost:3001, :3000 and :8000 unless set
#   DAST_OUT           folder for report.json and ZAP's own log (not kept unless set)
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
# ZAP 2.17.1 of 29 Nov 2026. New versions bring new attacks, so move it now and then.
ZAP_IMAGE=zaproxy/zap-stable@sha256:d0fa70b1d435b883ed66ab97f8b50a5406dc75e9fbaeef80a8884293c8f9437c
name="agrimate-dast-$RANDOM"
trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT
# Everything runs in the container and files go in and out with `docker cp`: in Cloud Build this script talks to
# another machine's daemon, where neither this folder nor "localhost" is the same. The scan needs no internet.
docker create --name "$name" --network host \
  -e WEB="${WEB:-http://localhost:3001}" -e API="${API:-http://localhost:3000}" -e ML="${ML:-http://localhost:8000}" \
  "$ZAP_IMAGE" python3 -u /zap/dast/scan.py >/dev/null
docker cp . "$name:/zap/dast" >/dev/null
rc=0; docker start -a "$name" || rc=$?
if [ -n "${DAST_OUT:-}" ]; then
  mkdir -p "$DAST_OUT"
  docker cp "$name:/zap/wrk/report.json" "$DAST_OUT/" >/dev/null || true
  docker cp "$name:/home/zap/.ZAP/zap.log" "$DAST_OUT/" >/dev/null || true
fi
exit "$rc"
