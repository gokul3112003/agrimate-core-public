#!/usr/bin/env bash
# Proves the backup can be restored: seeds a scratch database, backs it up, changes it, restores the backup into a
# second scratch database and compares every row, the schema and the running API. About 20 s. CI runs it.
#
#   (cd backend && npm run build) && PG_ADMIN_URL=postgres://postgres:postgres@127.0.0.1:5432/postgres bash scripts/db/restore_drill.sh
#
# It creates and drops only agrimate_drill_src and agrimate_drill_dst.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ADMIN="${PG_ADMIN_URL:?set PG_ADMIN_URL to a server where scratch databases may be created}"
BASE="${ADMIN%/*}"; SRC="$BASE/agrimate_drill_src"; DST="$BASE/agrimate_drill_dst"; PORT="${DRILL_PORT:-4490}"
WORK="$(mktemp -d)"; API=""; fails=0
sql() { psql "$1" -XAtq -v ON_ERROR_STOP=1 -c "$2"; }
drop() { sql "$ADMIN" "DROP DATABASE IF EXISTS agrimate_drill_src WITH (FORCE)"; sql "$ADMIN" "DROP DATABASE IF EXISTS agrimate_drill_dst WITH (FORCE)"; }
finish() { [ -z "$API" ] || { kill "$API" 2>/dev/null && wait "$API" 2>/dev/null; } || true; drop 2>/dev/null || true; rm -rf "$WORK"; }
trap finish EXIT
check() { if [ "$2" = "$3" ]; then echo "ok   $1${4:+  ($4)}"; else echo "FAIL $1: expected [$3], got [$2]"; fails=$((fails + 1)); fi; }
# Row count and an order-free checksum of every column of every row, per table.
fingerprint() {
  sql "$1" "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1" | while read -r t; do
    echo "$t $(sql "$1" "SELECT count(*), md5(coalesce(string_agg(md5(t::text), '' ORDER BY md5(t::text)), '')) FROM \"$t\" t")"
  done
}
# Postgres prints a varchar "IN (...)" check differently after a reload: the cast to text moves inside the list. Same rule,
# so on those lines only the casts and brackets are dropped; the column, the values and their order still have to match.
schema() {
  pg_dump --schema-only --no-owner --no-privileges "$1" | grep -vE '^(\\(un)?restrict|--|$)' \
    | sed -E '/= ANY \(/ { s/::character varying|::text|\[\]//g; s/[()]//g }'
}

export NODE_ENV=production JWT_SECRET; JWT_SECRET="$(openssl rand -hex 32)"
export BACKUP_DIR="$WORK/backups" BACKUP_PASSPHRASE_FILE="$WORK/key"; openssl rand -hex 32 >"$BACKUP_PASSPHRASE_FILE"
drop 2>/dev/null; sql "$ADMIN" "CREATE DATABASE agrimate_drill_src"; sql "$ADMIN" "CREATE DATABASE agrimate_drill_dst"
cd "$ROOT/backend"
DATABASE_URL="$SRC" node dist/migrate.js >/dev/null
sql "$SRC" "
  INSERT INTO users (phone_number, full_name, role, preferred_language, village)
    SELECT '+9198' || lpad(i::text, 8, '0'), (ARRAY['Gokul', 'முருகன்', 'सीता देवी', 'O''Brien; --'])[1 + i % 4], 'FARMER', 'ta', E'line one\nline two' FROM generate_series(1, 300) i;
  INSERT INTO consents (user_id, notice_version, adult_confirmed) SELECT id, 'drill', true FROM users;
  INSERT INTO sessions (id, user_id, expires_at) SELECT uuid_generate_v4(), id, now() + interval '7 days' FROM users;
  INSERT INTO listings (farmer_id, crop_type, quantity_kg, desired_price_per_kg, pickup_location, available_from_date)
    SELECT id, 'நெல்', 100.25 + n, 21.75, 'Salem', CURRENT_DATE FROM users, generate_series(1, 3) n;
  INSERT INTO orders (farmer_id, item_type, item_name, quantity, unit, total_cost) SELECT id, 'FERTILISER', 'Urea 45 kg', 2, 'bag', 533.00 FROM users;
  INSERT INTO audit_events (event, user_id, detail) SELECT 'sign_in', id, '{\"k\": [1, null, \"ü\"]}' FROM users;"
fingerprint "$SRC" >"$WORK/before"

DATABASE_URL="$SRC" bash "$ROOT/scripts/db/backup.sh"
file="$(ls "$BACKUP_DIR"/agrimate-*.dump.gpg)"
check "the backup file is encrypted (no table name or phone number readable)" "$(grep -caE 'listings|\+9198|PGDMP' "$file" || true)" 0

# After the backup: one farmer erases the account, another signs out.
gone="$(sql "$SRC" "SELECT id FROM users WHERE phone_number = '+919800000007'")"
out="$(sql "$SRC" "SELECT id FROM users WHERE phone_number = '+919800000008'")"
sql "$SRC" "DELETE FROM users WHERE id = '$gone'; UPDATE sessions SET revoked_at = now(), revoked_reason = 'sign_out' WHERE user_id = '$out'"
line="{\"time\":\"2026-12-01T10:00:00.000Z\",\"severity\":\"INFO\",\"message\":\"[SECURITY] account_erased\",\"requestId\":\"-\",\"user\":\"$gone\",\"session\":\"$out\"}"

DATABASE_URL="$SRC" bash "$ROOT/scripts/db/restore.sh" "$file" >/dev/null 2>&1 && r=restored || r=refused
check "restoring over a database that has tables is refused" "$r" refused
echo tampered >"$WORK/bad.dump.gpg"
DATABASE_URL="$DST" bash "$ROOT/scripts/db/restore.sh" "$WORK/bad.dump.gpg" >/dev/null 2>&1 && r=restored || r=refused
check "a damaged backup is refused" "$r" refused
t0=$(date +%s%N); DATABASE_URL="$DST" bash "$ROOT/scripts/db/restore.sh" "$file" >/dev/null; ms=$((($(date +%s%N) - t0) / 1000000))
fingerprint "$DST" >"$WORK/after"
check "every row of every table is back, unchanged" "$(cat "$WORK/after")" "$(cat "$WORK/before")" "$(wc -l <"$WORK/after") tables, $(awk '{split($2, a, "|"); n += a[1]} END {print n}' "$WORK/after") rows, ${ms} ms"
check "schema, constraints and indexes are identical" "$(schema "$DST" | md5sum)" "$(schema "$SRC" | md5sum)"

DATABASE_URL="$DST" node dist/afterRestore.js </dev/null >/dev/null 2>&1 && r=ran || r=refused
check "the after-restore step refuses to guess that nobody was erased" "$r" refused
echo "$line" | DATABASE_URL="$DST" node dist/afterRestore.js
check "the account erased after the backup is erased again, with its listings" "$(sql "$DST" "SELECT (SELECT count(*) FROM users WHERE id = '$gone') + (SELECT count(*) FROM listings WHERE farmer_id = '$gone')")" 0
check "its sealed copy expires a year after the first erasure, not after the restore" "$(sql "$DST" "SELECT (erase_after AT TIME ZONE 'UTC')::date FROM retention_holds WHERE user_ref = '$gone'")" 2027-12-01
check "no session from the backup is live, so a sign-out is not undone" "$(sql "$DST" "SELECT count(*) FROM sessions WHERE revoked_at IS NULL")" 0
check "nobody else was erased" "$(sql "$DST" "SELECT count(*) FROM users")" 299

DATABASE_URL="$DST" PORT="$PORT" MIGRATE_ON_START=1 SMS_PROVIDER=demo ALLOW_DEMO_OTP=1 OTP_DEMO_NUMBERS=9999900001 OTP_DEMO_CODE=246810 node dist/index.js >"$WORK/api.log" 2>&1 & API=$!
for _ in $(seq 40); do curl -fs "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && break; sleep 0.25; done
check "the API starts on the restored database" "$(curl -s "http://127.0.0.1:$PORT/health" | grep -o '"db":true')" '"db":true'
check "and serves the restored listings" "$(curl -s "http://127.0.0.1:$PORT/api/listings" | grep -c 'நெல்')" 1
[ "$fails" = 0 ] || { echo "$fails checks failed"; tail -5 "$WORK/api.log" 2>/dev/null; exit 1; }
