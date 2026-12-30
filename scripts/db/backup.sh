#!/usr/bin/env bash
# One encrypted, checked backup of the AGRIMATE database. Run it daily (DEPLOYMENT.md, "Backups").
#
#   DATABASE_URL=postgres://... BACKUP_PASSPHRASE_FILE=/root/agrimate-backup.key bash scripts/db/backup.sh
#   PG_EXEC="docker compose --env-file prod.env -f docker-compose.prod.yml exec -T db" ... # Postgres tools inside the db container
#
# Writes $BACKUP_DIR/agrimate-<UTC time>.dump.gpg (AES-256) and its .sha256, then deletes this script's own
# backups older than BACKUP_KEEP_DAYS (default 30, the limit in docs/security/privacy-and-retention.md).
# Exits non-zero, leaving no partial file, if the dump, the encryption or the read-back fails.
# Keep the passphrase somewhere other than the backups: without it they cannot be restored.
set -Eeuo pipefail
umask 077
: "${DATABASE_URL:?set DATABASE_URL to the database to back up}"
: "${BACKUP_PASSPHRASE_FILE:?set BACKUP_PASSPHRASE_FILE to a file holding a long random passphrase (openssl rand -hex 32)}"
[ "$(tr -d '\n' <"$BACKUP_PASSPHRASE_FILE" | wc -c)" -ge 32 ] || { echo "backup: the passphrase in $BACKUP_PASSPHRASE_FILE is shorter than 32 characters" >&2; exit 1; }
DIR="${BACKUP_DIR:-./backups}"
KEEP="${BACKUP_KEEP_DAYS:-30}"
[[ "$KEEP" =~ ^[0-9]+$ ]] && [ "$KEEP" -ge 1 ] && [ "$KEEP" -le 30 ] || { echo "backup: BACKUP_KEEP_DAYS must be 1 to 30" >&2; exit 1; }
read -r -a RUN <<<"${PG_EXEC:-}"
GPG=(gpg --batch --quiet --no-tty --pinentry-mode loopback --passphrase-file "$BACKUP_PASSPHRASE_FILE")

mkdir -p "$DIR"
name="agrimate-$(date -u +%Y%m%dT%H%M%SZ).dump.gpg"
tmp="$DIR/.$name.partial"
trap 'rm -f "$tmp"' EXIT

${RUN[@]+"${RUN[@]}"} pg_dump --format=custom --no-owner --no-privileges "$DATABASE_URL" \
  | "${GPG[@]}" --symmetric --cipher-algo AES256 --output "$tmp"
# Read all of it back: decrypt (gpg checks integrity at the end), unpack every row, and find the table every AGRIMATE
# database has. grep -c, not -q: -q would close the pipe early and leave the rest unread.
found=$("${GPG[@]}" --decrypt "$tmp" | ${RUN[@]+"${RUN[@]}"} pg_restore --file=- | grep -c '^COPY public.schema_migrations ') \
  || { echo "backup: the file could not be read back" >&2; exit 1; }
[ "$found" = 1 ] || { echo "backup: the file does not hold an AGRIMATE database" >&2; exit 1; }

mv "$tmp" "$DIR/$name"
(cd "$DIR" && sha256sum "$name" >"$name.sha256")
find "$DIR" -maxdepth 1 -type f \( -name 'agrimate-*Z.dump.gpg' -o -name 'agrimate-*Z.dump.gpg.sha256' \) -mmin "+$((KEEP * 1440))" -print -delete \
  | sed 's/^/backup: deleted (past retention) /'
echo "backup: $DIR/$name ($(stat -c %s "$DIR/$name") bytes)"
