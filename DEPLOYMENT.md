# Deploying AGRIMATE

Two ways to run it outside a laptop. Option A costs only the VM. Option B uses free tiers, except
that the ML service needs more memory than a 512 MB free instance has (see below). What was tested, and what
still needs the owner, is in [docs/PRODUCTION_READINESS.md](docs/PRODUCTION_READINESS.md).
Before real farmers sign in, read [Running it with real farmers' data](#running-it-with-real-farmers-data).

## Option A: one machine, Docker Compose

Any VM with Docker (2 vCPU, 2 GB RAM is enough for a demo):

```bash
git clone <this repo> && cd agrimate-core
JWT_SECRET=$(openssl rand -hex 32) docker compose up -d --build --wait
```

This starts Postgres, the API (:3000), the ML service (:8000) and the web app (:3001). The defaults
are demo settings: sign-in uses the demo numbers, no SMS is sent, and the page says so.

For a real domain use `docker-compose.prod.yml` instead. It has no demo defaults (a missing secret stops it),
runs the app containers read-only and without capabilities, restarts them after a crash, keeps the database
on an internal network, and listens on 127.0.0.1 only:

```bash
cp prod.env.example prod.env && chmod 600 prod.env     # fill it in; *.env is git-ignored
docker compose --env-file prod.env -f docker-compose.prod.yml up -d --build --wait
```

The public URLs are baked into the web app when it is built, so rebuild `web` after changing them. A TLS reverse
proxy on the same machine is the only way in. With Caddy, which gets the certificates itself:

```caddyfile
app.example.in {
	reverse_proxy 127.0.0.1:3001
}
api.example.in {
	reverse_proxy 127.0.0.1:3000
}
reader.example.in {
	reverse_proxy 127.0.0.1:8000
}
```

`TRUST_PROXY` is 1 in that file, so rate limits see the farmer's address and not the proxy's. Raise it only if there
is another proxy in front.

### Security updates

Images do not update themselves. Every two weeks, and when the scan of the build turns red:

```bash
C="docker compose --env-file prod.env -f docker-compose.prod.yml"
git pull && $C build --no-cache      # fetches today's Alpine and Debian updates
bash scripts/scan_images.sh          # stops with FAIL while a serious known hole has a fix
$C up -d --wait                      # restarts what changed, the database included
```

What the scan prints and what to do about it: [docs/CLOUD_BUILD.md](docs/CLOUD_BUILD.md#the-scan).

### Watching it

- `GET /health` on the API answers 503 while the database is away; the reader and the web app have their own checks.
- `GET /metrics` on the API and the reader gives Prometheus counters, response times and, on the reader, cards being
  read and waiting. It answers 404 until `METRICS_TOKEN` (16+ characters) is set, then needs
  `Authorization: Bearer <token>`.
- Logs are one JSON object per line in production (`LOG_FORMAT=text` for reading by eye). They hold ids and
  timings, never a phone number, an address or a file name.
- Alert on: `/health` failing for 2 minutes, any 5xx, a daily job that exits non-zero, and no backup file newer than
  26 hours. No alert is set up here, because that needs the host.

## Option B: split across free hosts

### 1. Database (Neon)

Create a free project at [neon.tech](https://neon.tech/) and copy the connection string
(`postgresql://…?sslmode=require`). Tables are created by the API on start: numbered migrations in
`backend/migrations`, serialised by a Postgres advisory lock (ADR-0010). To run them by hand
instead, set `MIGRATE_ON_START=0` and run `npm run migrate:prod` with `DATABASE_URL` set. A database
made from the old `schema.sql` is adopted, not re-created.

### 2. API (Render web service, root directory `backend`)

- Build: `npm ci && npm run build`. Start: `npm start`.
- Environment:
  - `DATABASE_URL`: the Neon string.
  - `NODE_ENV=production`.
  - `JWT_SECRET`: a fresh `openssl rand -hex 32`. Never reuse a value from a doc or an example:
    anyone who knows it can sign valid tokens. The API refuses to start without one.
  - `OTP_PEPPER`: another long random string.
  - `CORS_ORIGINS`: the web app's URL, for example `https://agrimate.vercel.app`.
  - `TRUST_PROXY=1`, because Render sits in front of the app.
  - Sign-in, one of:
    - `SMS_PROVIDER=msg91`, `MSG91_AUTH_KEY`, `MSG91_TEMPLATE_ID`. This needs DLT registration and an
      approved template that contains the OTP variable (ADR-0009).
    - `SMS_PROVIDER=demo`, `ALLOW_DEMO_OTP=1`, `OTP_DEMO_NUMBERS`, `OTP_DEMO_CODE`. These are demo
      numbers only, labelled on the sign-in page.
    - With neither set, `/auth/send-otp` answers 503 in production and nobody can sign in.
  - Privacy (ADR-0011). With real SMS, the API refuses to start without the first two:
    - `PRIVACY_CONTACT_EMAIL`: a monitored address, shown on the privacy notice.
    - `GRIEVANCE_OFFICER_NAME`: the person who answers grievances within 24 hours / 7 days.
    - `GRIEVANCE_ADDRESS` (optional): a postal address for the notice.
    - `SESSION_IDLE_HOURS` (default 72, 1–168), `REAUTH_WINDOW_MINUTES` (default 10, 1–60),
      `RETENTION_DAYS` (default 365; at least 365 with real SMS). Malformed values stop the API.

### 3. ML service (Render web service from `ml/Dockerfile`)

Use the Dockerfile: it installs the pinned OpenCV and ONNX Runtime wheels and the DejaVu fonts, and
runs as a non-root user.

- Environment: `CORS_ORIGINS` set to the web app's URL. `AGRIMATE_READER=offline` is the default, and
  the reader needs no API key.
- Memory: the service peaked at about 810 MiB on a 4-CPU cloud VM ([ml/bench/README.md](ml/bench/README.md)).
  That does not fit a 512 MB free instance. Use a plan with at least 1 GB, or Option A on one VM.
- Uploads on their way in are kept in `/tmp`, at most 96 MB of them together (`AGRIMATE_UPLOADS_MB`). Where `/tmp` is memory
  (Cloud Run), add that to the plan, or set a lower number. An upload that stops for 30 s is ended (408).
- Optional legacy keys: `ANTHROPIC_API_KEY` (cloud reader with `AGRIMATE_READER=cloud`,
  `/api/soil-score`) and `OPENAI_API_KEY` (`/api/voice`). Without them those endpoints answer 503.

### 4. Web app (Vercel, root directory `frontend`)

- Framework preset: Next.js.
- Environment: `NEXT_PUBLIC_API_URL` (the API URL) and `NEXT_PUBLIC_ML_URL` (the ML URL).
- There is no service worker, so the app does not load without a connection.

Free Render services sleep when idle. The first request after a sleep takes tens of seconds, so
open all three URLs a minute before a demo.

## Running it with real farmers' data

The checks below are the operator's part of [docs/security/README.md](docs/security/README.md).
None of them is automatic.

1. **Daily retention job.** Run `node dist/purge.js` (in the API image, or
   `docker compose exec api node dist/purge.js`) once a day from cron or the host's scheduler, and
   alert when it exits non-zero:

   ```cron
   30 2 * * *  cd /srv/agrimate-core && docker compose exec -T api node dist/purge.js >> /var/log/agrimate-purge.log 2>&1
   ```

2. **Logs.** Compose keeps 200 MB per container and then drops the oldest: about 19 hours at 10 requests a second. Send the API's stdout (request lines and `[SECURITY]` events), the proxy logs and the
   database logs to a store that keeps them for at least 180 days, in India (CERT-In directions, 28 Apr 2022). Sync the
   host clock to NIC or NPL NTP servers (`time.nplindia.org`, `samay1.nic.in`).
3. **Incident contacts.** Register a point of contact with CERT-In, and fill in who is on call in
   [docs/security/incident-response.md](docs/security/incident-response.md).
4. **Backups.** `scripts/db/backup.sh` writes an encrypted, read-back-checked dump and deletes its own files after
   30 days. Copy the files to another machine in India, and keep the passphrase apart from them:

   ```cron
   0 2 * * *  cd /srv/agrimate-core && PG_EXEC="docker compose --env-file prod.env -f docker-compose.prod.yml exec -T db" DATABASE_URL="postgresql:///agrimate?user=agrimate" BACKUP_PASSPHRASE_FILE=/root/agrimate-backup.key BACKUP_DIR=/var/backups/agrimate bash scripts/db/backup.sh
   ```

   To restore, stop the API, then restore into a new empty database and repair it **before the API takes traffic**:

   ```bash
   C="docker compose --env-file prod.env -f docker-compose.prod.yml"
   $C stop api && $C exec -T db createdb -U agrimate restored
   PG_EXEC="$C exec -T db" DATABASE_URL="postgresql:///restored?user=agrimate" BACKUP_PASSPHRASE_FILE=/root/agrimate-backup.key \
     bash scripts/db/restore.sh /var/backups/agrimate/agrimate-<time>.dump.gpg
   DB_PASSWORD=$(sed -n 's/^DB_PASSWORD=//p' prod.env)
   grep -h account_erased <api logs since the backup> | $C run --rm -T --no-deps \
     -e DATABASE_URL="postgresql://agrimate:$DB_PASSWORD@db:5432/restored" api node dist/afterRestore.js
   $C exec -T db psql -U agrimate -d postgres -c 'ALTER DATABASE agrimate RENAME TO agrimate_old' -c 'ALTER DATABASE restored RENAME TO agrimate'
   $C start api          # drop agrimate_old once the data has been checked
   ```

   `afterRestore.js` erases again every account erased since the backup, and signs everyone out so that no
   ended session comes back. `scripts/db/restore_drill.sh` proves the whole path on scratch databases in seconds.
   A daily dump can lose up to a day of listings; a managed database with point-in-time recovery loses minutes.
5. **Keep the cloud reader off.** Don't set `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` until the privacy
   notice names those processors and the cross-border transfer (gap G10).
