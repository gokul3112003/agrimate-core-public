#!/usr/bin/env bash
# Restore a backup made by backup.sh into an EMPTY database. It never touches a database that has tables.
#
#   DATABASE_URL=postgres://.../agrimate_restored BACKUP_PASSPHRASE_FILE=... bash scripts/db/restore.sh backups/agrimate-<time>.dump.gpg
#
# One transaction: a failed restore leaves the database empty. PG_EXEC works as in backup.sh.
# Afterwards, before the API takes traffic, repeat the erasures made since the backup and end old sessions:
#   grep -h account_erased <api logs since the backup> | DATABASE_URL=... node dist/afterRestore.js
set -Eeuo pipefail
FILE="${1:?usage: restore.sh <backup file>}"
: "${DATABASE_URL:?set DATABASE_URL to the empty database to restore into}"
: "${BACKUP_PASSPHRASE_FILE:?set BACKUP_PASSPHRASE_FILE}"
read -r -a RUN <<<"${PG_EXEC:-}"

if [ -f "$FILE.sha256" ]; then (cd "$(dirname "$FILE")" && sha256sum --check --quiet "$(basename "$FILE").sha256"); else echo "restore: no .sha256 beside the file, not checked" >&2; fi
tables=$(${RUN[@]+"${RUN[@]}"} psql "$DATABASE_URL" -XAtc "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')" </dev/null)
[ "$tables" = 0 ] || { echo "restore: the target database already has $tables tables. Create an empty one and restore into that." >&2; exit 1; }

gpg --batch --quiet --no-tty --pinentry-mode loopback --passphrase-file "$BACKUP_PASSPHRASE_FILE" --decrypt "$FILE" \
  | ${RUN[@]+"${RUN[@]}"} pg_restore --no-owner --no-privileges --exit-on-error --single-transaction --dbname "$DATABASE_URL"
echo "restore: done. Now run dist/afterRestore.js (see the top of this file) before starting the API."
