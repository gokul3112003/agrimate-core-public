# ADR-0011: Server-side sessions, recorded consent, data rights and a security log, built to India's DPDP rules

- Status: Proposed
- Date: 2026-12-08
- Decider: Gokul Rajasekar

## Context

Before this change, a sign-in was a 7-day JWT that the server could not take back. Sign-out only
cleared the browser. Nothing recorded that a farmer had seen a privacy notice. A farmer could not
download, correct or delete their data. Nothing logged sign-ins, failures or deletions.

India's Digital Personal Data Protection Act 2023 and its Rules (G.S.R. 846(E), 13 Nov 2025) cover
this app as soon as it holds real farmers' phone numbers. Most duties of a Data Fiduciary apply from
**13 May 2027** (Rule 1(4)), and a startup gets no automatic exemption. A pilot that starts now runs
into that date. The duties that matter here:

- A notice, then consent by a clear affirmative act: Act s.5, s.6; Rule 3.
- No child's data without verifiable parental consent: s.9; Rule 10.
- Security safeguards, including logs kept one year: s.8(5); Rule 6(1)(e).
- Erasure on withdrawal, with processing records kept one year: s.8(7); Rule 8(3).
- Access, correction and erasure: s.11, s.12.
- Grievance redress: s.13.

OWASP ASVS 5.0.0 chapter V7 asks for the same things on the engineering side:

- Sessions the server can end: 7.4.1, 7.4.2.
- Idle and absolute timeouts: 7.3.1, 7.3.2.
- A user who can see their sessions and end them: 7.5.2.

An external red-team review (ChatGPT, 8 Dec 2026) raised two more points, both checked against the
standard before acting:

1. A person holding an unlocked, shared phone could download a farmer's data, delete the account or
   sign the farmer's other devices out.
2. Keeping a full copy of a deleted account for a year keeps more than the law asks for.

## Decision

1. **Server-side sessions.** Each sign-in writes a row in `sessions`, and the JWT carries its id
   (`sid`). Every request checks the row.
   - The absolute lifetime is 7 days. The idle limit is 72 hours (`SESSION_IDLE_HOURS`, 1–168).
   - An account has at most 10 live sessions; the oldest is ended when another starts.
   - Sign-out and sign-out-all end the rows. Deleting the account deletes them by cascade.
   - A token without `sid` is refused. If the session store is down, the API answers 500 instead of
     signing anyone out.
   - The phone number is no longer in the token.
2. **Step-up before risky actions** (ASVS 7.5.2). Three actions need a sign-in or a fresh code from
   the last 10 minutes (`REAUTH_WINDOW_MINUTES`, 1–60):
   - downloading your data;
   - deleting the account;
   - signing *other* devices out.
   Otherwise the API answers `403 reauth_required`. The app then sends a code to the account's own
   number (`POST /auth/reauth/send-otp`; the number comes from the database, never from the
   request). Confirming the code (`/auth/reauth/verify-otp`) restarts that session's clock.
   Signing this device out never needs a code.
3. **Consent at sign-in.** Both sign-in calls must carry the current `noticeVersion` and
   `adult: true`. The box is unticked by default, and Send code stays disabled until it is ticked.
   - One row per person and notice version goes in `consents`.
   - Changing the notice text means bumping `NOTICE_VERSION` in the backend and the frontend; a
     unit test fails if the two differ.
   - Withdrawing consent means deleting the account, because the service cannot run without the
     phone number.
4. **Rights** under `/api/me`:
   - Correct your profile with a strict schema.
   - Download everything as one JSON file. The file names the SMS processor, the purposes, what is
     public, and the retention rule.
   - List your sessions and end any of them.
   - Delete your account by typing `DELETE`.
5. **Erasure in one SQL statement.**
   - The statement deletes the user row, which cascades to listings, orders, farms, crops, sensors,
     sessions and consents. It also deletes the number's sign-in code records.
   - In the same statement, it writes a sealed copy to `retention_holds`. No route reads that table.
   - The copy holds only what a rule names, listed in `retainedOnErasure()`:
     - the registration details (IT Rules 2021 r.3(1)(h));
     - consents, sessions and sign-in code records (security logs and traffic data: Rule 6(1)(e),
       Rule 8(3));
     - listings and orders (Rule 8(3)'s own purchase illustration).
   - Farms, crops, sensors and profile extras are deleted and not copied.
   - The copy is deleted after `RETENTION_DAYS` (365 by default; a real deployment cannot set less).
     One clock started at erasure is at least a year after every processing event, so it meets each
     rule's minimum.
   - A sale record in `transactions` blocks the delete with `409`, and nothing changes. No route
     writes that table yet.
6. **Security log.**
   - These events go to `audit_events` and to one `[SECURITY]` line on stdout: sign-in, failed
     sign-in, sign-out, sign-out-all, session ended, step-up confirmed or failed, consent, profile
     change, export, erasure and refused erasure.
   - No event holds a phone number or a code. A failed sign-in carries a 64-bit HMAC pseudonym of
     the number, so repeated guessing at one number shows up without the number being logged.
   - If the database write fails, the stdout line is still written, plus an error line.
7. **Retention job.** `npm run purge` (`node dist/purge.js` in the image) runs daily. It deletes
   expired sealed copies, plus security events, sign-in code records and ended sessions older than
   `RETENTION_DAYS`.
8. **Start-up checks.**
   - With real SMS on, the API will not start without `PRIVACY_CONTACT_EMAIL` and
     `GRIEVANCE_OFFICER_NAME` (DPDP s.8(9), s.13; IT Rules r.3(2)), or with `RETENTION_DAYS` below
     365.
   - Malformed timeout or retention values stop it in every mode.
9. **Notice page** at `/privacy`. It lists each item of data with its purpose and how long it is
   kept. It also covers what is *not* kept, the processors, the rights and how to use them, the
   grievance contact (read from `/auth/config`) and the Data Protection Board.
10. **Strict Content-Security-Policy.**
    - `src/proxy.ts` makes a new nonce for every page.
    - `script-src 'self' 'nonce-…' 'strict-dynamic'`, with no `'unsafe-inline'`.
    - `connect-src` allows only the API and ML origins.
    - `object-src 'none'`, `base-uri 'none'` and `frame-ancestors 'none'`.
    - Pages are rendered per request for this (`connection()` in the root layout).
    - The browser test fails on any CSP violation.

## Alternatives considered

- **Short-lived JWT plus a refresh token.** This still needs a server-side store to revoke the
  refresh token. That is a second token to protect on a shared phone, for no gain at this scale. A
  session row checked on every request is simpler, and it revokes at once.
- **An `httpOnly` cookie instead of `localStorage`.** This is the right end state. It waits until
  the web app and the API share a site; on the free-host split they are cross-site, and that needs
  CSRF tokens and `SameSite=None`. The nonce CSP and `connect-src` reduce the risk until then.
- **Keeping the whole account for a year after deletion.** This is simpler, but it keeps farm and
  sensor data that no rule asks for. Rejected after the red-team review.
- **A per-item clock for each held record.** This is more precise. A single 365-day clock from
  erasure covers every rule's minimum, so the extra work buys little until there is a lawyer's
  retention schedule.
- **SMS step-up for every write.** Rejected: it costs money per code and adds friction. Only three
  actions are hard to undo or expose everything, and those three get step-up.
- **Age verification beyond self-declaration.** Rule 10 sets out how to check that a *parent* is an
  identifiable adult before a child's data is processed. The fiduciary may use identity and age
  details it already holds, details the parent volunteers, or a token from an entity the law
  entrusts, such as DigiLocker. This pilot admits adults only and takes no children's data. A
  self-declared 18+ box does not prove age. Reliable age assurance would need DigiLocker or
  something similar, which is out of scope for the pilot. This is written down as a gap (G2).

## Consequences

- One extra indexed query per authenticated request. `last_seen_at` is written at most every 5
  minutes.
- A farmer on a shared phone, whose family can read the same SMS, is not protected by step-up from
  those family members. Only a farmer-held PIN or passkey would do that (gap G4 in
  `docs/security/README.md`).
- The notice is in English only. Act s.5(3) requires English or any Eighth Schedule language to be
  offered: Tamil and Hindi first (gap G1).
- `REAUTH_WINDOW_MINUTES` and `SESSION_IDLE_HOURS` are deployment settings. They are validated at
  start-up, not silently defaulted.

## How we will know it worked

- `backend/tests/stepup.test.ts`, `auth.test.ts` and `me.test.ts` cover the timeouts, the cap,
  revocation, step-up, consent and the erasure SQL. They use a clock the tests move.
- `backend/tests/pg/privacy.test.ts` checks the same rules on real Postgres:
  - the cascade removes every row;
  - the sealed copy holds no farms;
  - the step-up clock moves in SQL;
  - purge deletes only what is past retention.
- The browser test, 22 steps, covers:
  - consent before any code is sent;
  - two devices listed;
  - export;
  - server-side sign-out, and that a slow answer from an earlier session changes nothing in the page
    (more cases in `scripts/chaos/late_answers.cjs`);
  - deletion;
  - zero CSP violations.
