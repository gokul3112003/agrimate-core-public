# Personal data inventory and retention schedule

Every place AGRIMATE keeps personal data: why it is kept, how long, and what deletes it. This page
matches the privacy notice (`frontend/src/app/privacy/page.tsx`) and the code. If one of them
changes, change the others and bump `NOTICE_VERSION` in the backend and the frontend.

## Inventory

| Data | Where | Purpose | Kept | Deleted by |
|---|---|---|---|---|
| Mobile number | `users.phone_number` | Sign-in; identify the account | While the account exists | Erasure |
| Name, language, village, district, state | `users` | Name on listings; app language | While the account exists, or until cleared | `PATCH /api/me` with `null`; erasure |
| Produce listings | `listings` | Shown to buyers; active ones are public with the seller's name | While the account exists | Erasure (cascade) |
| Draft input orders | `orders` | The farmer's requests; no supplier is connected | While the account exists | Erasure (cascade) |
| Farms, crops, sensors | `farms`, `crops`, `sensors`, `sensor_readings` | Farm records | While the account exists | Erasure (cascade); **not** copied to the sealed copy |
| Consent records | `consents` | Proof of consent (DPDP s.6(10)) | While the account exists | Erasure (cascade) |
| Sessions | `sessions` | Sign-in, revocation, device list | 365 days after the session ends | Purge; erasure (cascade) |
| Sign-in code records (hash, attempts, times) | `otp_challenges` | Rate limits; misuse detection | 365 days | Purge; erasure |
| Security events | `audit_events` (no phone numbers) | Detect and investigate misuse: DPDP Rule 6(1)(e); CERT-In | 365 days | Purge |
| Sealed copy of an erased account | `retention_holds` | DPDP Rules 6(1)(e) and 8(3); IT Rules 2021 r.3(1)(h) | 365 days from erasure (`RETENTION_DAYS`) | Purge |
| Card photo | memory only | Read the card, make the plan | Not kept | Dropped after the request |
| Phone number and code in transit | SMS gateway (MSG91) | Deliver the code | The gateway's own retention, set by contract | — |
| Request logs and `[SECURITY]` lines | host stdout | Operations; CERT-In direction (iv) | At least 180 days, in India (host setting) | Host log rotation |

### What the sealed copy holds

`retainedOnErasure()` in `backend/src/me.ts` keeps:

- **Registration details:** id, phone number, name, role, and creation and update times.
- **Consents.**
- **Sessions:** created, last seen, expires, revoked.
- **Sign-in code records**, without code hashes.
- **Listings and orders.**
- **The legal basis.**

It does not hold farms, crops, sensors, language, village, district or state. Security events stay in
`audit_events` and are not copied. No route reads `retention_holds`; only the purge job deletes from
it.

## Retention job

Run this daily. Each run prints its counts, and a failed run exits non-zero so the scheduler shows it.

```bash
npm run purge                      # from backend/, development
node dist/purge.js                 # in the API image, production
docker compose exec api node dist/purge.js
```

It deletes these:

- sealed copies past their `erase_after`;
- security events older than `RETENTION_DAYS`;
- sign-in code records older than `RETENTION_DAYS`;
- sessions that ended more than `RETENTION_DAYS` ago.

`RETENTION_DAYS` defaults to 365. A deployment with real SMS refuses to start with less, because
Rule 8(3) sets one year as the minimum.

## Backups

A backup taken before an erasure still holds the erased account, and one taken before a sign-out still holds the
live session.

- `scripts/db/backup.sh` encrypts each backup (AES-256) and deletes its own files after `BACKUP_KEEP_DAYS`, which
  cannot be set above 30. Copies made elsewhere need the same limit.
- After any restore, before the API takes traffic, run `dist/afterRestore.js` with the `account_erased` log lines
  written since the backup. It erases those accounts again, with the sealed copy expiring on its first date, and ends
  every session. It refuses to run without a list, unless told `--no-erasures`. The restored database cannot supply
  that list itself: the erasures are newer than it is. This is one more reason to keep the API logs for 180 days.
