#!/usr/bin/env bash
# The "api", "web" and "reader" steps of cloudbuild.yaml: the commands of .github/workflows/ci.yml, on clean
# containers. Not meant for your own machine: it runs as root and installs packages.
# scripts/tests/test_cloudbuild.py fails when a command of ci.yml is missing here.
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cp -a "$repo" /src && cd /src     # the source folder itself stays clean for the other steps
export NEXT_TELEMETRY_DISABLED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore
run() { printf '\n+ %s\n' "$*"; "$@"; }
apt() { apt-get update -qq && apt-get install -y -qq --no-install-recommends "$@" >/dev/null; }

api() {
  apt curl gnupg openssl ca-certificates
  export PATH="$PATH:/node/bin"   # last: the Node image has a docker-entrypoint.sh too
  # The image's own start script, as in the service container of ci.yml. It listens on TCP only once it is ready.
  POSTGRES_PASSWORD=postgres POSTGRES_DB=agrimate_test docker-entrypoint.sh postgres >/tmp/postgres.log 2>&1 &
  for _ in $(seq 60); do pg_isready -q -h 127.0.0.1 -U postgres -d agrimate_test && break; sleep 1; done
  pg_isready -h 127.0.0.1 -U postgres -d agrimate_test || { cat /tmp/postgres.log; exit 1; }
  export PG_TEST_URL=postgresql://postgres:postgres@127.0.0.1:5432/agrimate_test
  export PG_ADMIN_URL=postgresql://postgres:postgres@127.0.0.1:5432/postgres
  cd backend
  run npm ci
  run npm run test:coverage
  run npm run build
  run npm run test:pg
  run bash ../scripts/db/restore_drill.sh
  run npm audit --omit=dev --audit-level=high
}

web() {
  cd frontend
  run npm ci
  run npm test
  run npm run typecheck
  run npm run lint -- --max-warnings 0
  # Source maps, so that the licence check sees which packages reach the browser. The shipped image has none.
  BROWSER_SOURCE_MAPS=1 run npm run build
  run npm run notices -- --check
  run npm audit --omit=dev --audit-level=high
}

reader() {
  # The fonts are the card generator's fixed set (ml/app/synth/cards.py CARD_FONTS).
  apt git fonts-dejavu-core fonts-liberation fonts-freefont-ttf
  # The claims check asks git for the file list. A build started with `gcloud builds submit` has no .git.
  git config --global --add safe.directory /src
  git rev-parse --verify -q HEAD >/dev/null || { git init -q . && git add -A -f; }
  run python scripts/check_claims.py --self-test
  run python scripts/check_claims.py
  run python scripts/check_vendored.py
  run python scripts/make_captions.py --check
  run pip install -q -r ml/requirements-dev.txt pip-audit==2.10.1
  run python scripts/audit_python.py
  export PYTEST_ADDOPTS=-rsfE
  run python -m pytest -q scripts/tests | tee /tmp/pytest.log
  run python scripts/mutation/run.py
  cd ml
  run python -m pytest -q --cov=app --cov-report=term | tee -a /tmp/pytest.log
  # A test that did not run must not look like a pass. One may be skipped: it compares the drawn cards with the
  # published set, pixel by pixel, and needs the font builds of the machine that drew them.
  if grep '^SKIPPED' /tmp/pytest.log | grep -v 'font files are other builds'; then
    echo "FAIL: the tests above were skipped"; exit 1
  fi
  run python -m app.cli synth --out /tmp/synth-ci --n 100 --seed 3 --split test
  run python -m app.cli eval /tmp/synth-ci --out /tmp/eval-ci --max-silent-upper 0.015 --min-coverage 0.85
  run python -m app.cli synth --out /tmp/synth-gov --n 100 --seed 3 --split test --layout national
  run python -m app.cli eval /tmp/synth-gov --out /tmp/eval-gov --max-silent-upper 0.015 --min-coverage 0.85
  run python -m app.cli synth --out /tmp/synth-low --n 100 --seed 3 --split test --layout lowered
  run python -m app.cli eval /tmp/synth-low --out /tmp/eval-low --max-silent-upper 0.015 --min-coverage 0.85
}

case "${1:-}" in
  api | web | reader) "$1" ;;
  *) echo "usage: $0 api|web|reader"; exit 2 ;;
esac
