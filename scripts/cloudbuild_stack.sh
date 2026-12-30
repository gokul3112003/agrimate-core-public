#!/usr/bin/env bash
# The "stack" step of cloudbuild.yaml: build the images, start the whole app, use it in a real browser, scan them.
#   1. docker-compose.yml: health, the card reader with no network, browser test, accessibility, recorded demo
#      (the "stack" job of .github/workflows/ci.yml)
#   2. docker-compose.prod.yml, the file a real server runs: the same browser test, on its own empty database
#   3. scripts/dast/run.sh on 2: ZAP attacks the website, the card reader and, signed in, the API
#   4. scripts/scan_images.sh on the images of 2: what is inside, under which licences, and no known serious hole that
#      has a fix
#
# A build step is a container that talks to the machine's Docker daemon, so "localhost" in it is not where the app
# listens. The browsers run in containers on the machine's own network, with a copy of the repository in a volume.
#
# Needs free ports 3000, 3001 and 8000. Works on any machine with Docker; it removes what it started.
# COMPOSE_EXTRA="-f other.yml" and E2E_DOCKER_ARGS add options, e.g. proxy settings on a developer machine.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
# The browser versions of ci.yml.
NODE_IMAGE=mcr.microsoft.com/playwright:v1.63.0-noble@sha256:eff16c30e6f3f4af0a03fa4b706120d5e9b0891c344a27d64559aff5900a4a27
PY_IMAGE=mcr.microsoft.com/playwright/python:v1.65.3-noble@sha256:480ed4660a817474a498c4d4f8cd58871a6d4354e57aa048d8ed53c3f2cc17f6
id="agrimate-build-$RANDOM"
read -r -a compose_extra <<<"${COMPOSE_EXTRA:-}"
read -r -a docker_extra <<<"${E2E_DOCKER_ARGS:-}"
work="$(mktemp -d)"
demo() { docker compose -p "$id" -f docker-compose.yml ${compose_extra[@]+"${compose_extra[@]}"} "$@"; }
prod() {
  docker compose -p "$id-prod" --env-file "$work/prod.env" -f docker-compose.prod.yml \
    ${compose_extra[@]+"${compose_extra[@]}"} "$@"
}
say() { printf '\n== %s\n' "$*"; }
finish() {
  rc=$?
  if [ "$rc" != 0 ]; then
    demo logs --no-color --tail 200 || true
    [ ! -f "$work/prod.env" ] || prod logs --no-color --tail 200 || true
  fi
  [ ! -f "$work/prod.env" ] || prod down -v --remove-orphans --rmi local >/dev/null 2>&1 || true
  demo down -v --remove-orphans --rmi local >/dev/null 2>&1 || true
  docker rm -f "$id-node" "$id-py" >/dev/null 2>&1 || true
  docker volume rm -f "$id-src" >/dev/null 2>&1 || true
  rm -rf "$work"
  [ "$rc" = 0 ] && echo "stack: PASS" || echo "stack: FAIL"
}
trap finish EXIT

say "Build and start every service (waits for all healthchecks)"
demo up -d --build --wait --wait-timeout 300

say "Browsers"
docker volume create "$id-src" >/dev/null
tar --exclude=./.git -cf - . | docker run --rm -i -v "$id-src:/src" --entrypoint tar "$NODE_IMAGE" -C /src -xf -
for kind in node py; do
  image="$NODE_IMAGE"; [ "$kind" = node ] || image="$PY_IMAGE"
  docker run -d --name "$id-$kind" --init --network host --shm-size 1g -v "$id-src:/src" -w /src \
    -e BASE_URL=http://localhost:3001 -e NODE_PATH=/pw/node_modules \
    ${docker_extra[@]+"${docker_extra[@]}"} "$image" sleep infinity >/dev/null
done
in_node() { docker exec "$id-node" "$@"; }
in_node npm install --no-save --no-audit --no-fund --prefix /pw playwright@1.63.0 axe-core@4.14.1
docker exec "$id-py" pip install -q --root-user-action=ignore --break-system-packages playwright==1.65.3

say "Health"
for url in :3000/health :8000/health :3001/ :3000/auth/config; do
  in_node curl -fsS -o /dev/null -w "%{http_code} %{url}\n" "http://localhost$url"
done

say "Offline CLI in the ml image with no network at all"
docker run --rm --network none "$(demo images -q ml)" agrimate plan samples/synthetic-card-3-p2o5.jpg --area 1 --unit acre

say "Browser end-to-end"
in_node node frontend/e2e/smoke.cjs
say "Accessibility"
in_node node frontend/e2e/a11y.cjs

say "Recorded demo (fresh database, no outside request)"
printf '#!/bin/sh\nexec docker exec -i %s-py python3 "$@"\n' "$id" >"$work/python"
chmod +x "$work/python"
AGRIMATE_PROJECT="$id" BUILD=0 PYTHON="$work/python" bash scripts/demo/run_demo.sh

say "Production file: start with fresh secrets and an empty database, then the browser test again"
demo down -v --remove-orphans >/dev/null 2>&1
secret() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; }
cat >"$work/prod.env" <<EOF
DB_PASSWORD=$(secret)
JWT_SECRET=$(secret)
OTP_PEPPER=$(secret)
WEB_ORIGIN=http://localhost:3001
PUBLIC_API_URL=http://localhost:3000
PUBLIC_ML_URL=http://localhost:8000
SMS_PROVIDER=demo
ALLOW_DEMO_OTP=1
OTP_DEMO_NUMBERS=9999900001,9999900002
OTP_DEMO_CODE=246810
PRIVACY_CONTACT_EMAIL=privacy@example.invalid
GRIEVANCE_OFFICER_NAME=Build check
EOF
prod up -d --build --wait --wait-timeout 300
in_node node frontend/e2e/smoke.cjs
say "The website takes no data, shows its licences and converts no pictures"
in_node node frontend/e2e/surface.cjs
say "Forms on a slow connection"
in_node node frontend/e2e/slow-network.cjs

say "Attack it with ZAP, on a fresh database"
prod down -v --remove-orphans >/dev/null 2>&1
prod up -d --wait --wait-timeout 300
bash scripts/dast/run.sh

say "Contents of the shipped images, their licences, and known vulnerabilities"
prod down -v --remove-orphans >/dev/null 2>&1      # memory for the scanners
bash scripts/scan_images.sh "$id"-prod-{db,api,web,ml}
