# Security policy

Do not report security problems in public issues; use the private disclosure channels below.

Report a suspected vulnerability privately to the owner, either as a private security advisory on
this repository or by messaging @gokul3112003 on GitHub. Include the affected file, endpoint or
version and the steps to reproduce.

- Secrets never go in this repository. Configuration comes from environment variables; see the
  `.env.example` files.
- Never put real farmer data (names, phone numbers, survey numbers, card photos) in issues, commits
  or test fixtures. Use the synthetic card generator (`agrimate synth`).

## What is protected, and how

| Asset | Control | Test |
|---|---|---|
| Sign-in | 6-digit code from `crypto.randomInt`. Only `sha256(pepper:phone:code)` is stored and compared in constant time. The code expires in 5 minutes and allows 5 attempts, counted by one conditional `UPDATE` so parallel guesses cannot exceed it. A number can ask once per 30 s and 5 times an hour (both held in Postgres); an IP gets 10 sign-in requests per 15 minutes. | `backend/tests/pg/attack.test.ts`: 30 concurrent wrong guesses spend at most 5 attempts |
| Session | HS256 JWT naming a server-side session row (`sid`); the algorithm is pinned, so `alg: none` is refused, and production refuses a secret under 32 characters. Every request checks the row: sign-out, sign-out-all, a 72-hour idle limit, a 7-day absolute limit and a cap of 10 live sessions all take effect at once. Deleting the account deletes its sessions. | `backend/tests/auth.test.ts`, `tests/pg/privacy.test.ts` |
| Risky actions on a shared phone | Downloading all data, deleting the account and signing other devices out need a sign-in or a fresh code from the last 10 minutes (`403 reauth_required`, then `/auth/reauth/*`). The code goes to the account's own number from the database. | `backend/tests/stepup.test.ts` |
| Consent and data rights | Sign-in needs the current notice version and an 18+ confirmation (box unticked by default). Farmers can download, correct and delete their data. Erasure is one SQL statement that keeps a sealed copy of only the records a rule names, for 365 days. | `backend/tests/me.test.ts`, `tests/pg/privacy.test.ts` |
| Security log | Sign-in, failures, sign-out, step-up, consent, export and erasure go to `audit_events` and stdout. They hold no phone numbers or codes, and are purged after 365 days. | same files |
| Browser | A per-request nonce CSP (`script-src 'nonce-…' 'strict-dynamic'`, no `unsafe-inline`); `connect-src` limited to the API and ML origins; `frame-ancestors 'none'`. The browser test fails on any CSP violation. | `frontend/tests/csp.test.ts`, `frontend/e2e/smoke.cjs` |
| Dependencies | CI fails on any high or critical advisory in npm production dependencies (backend, frontend) or in `ml/requirements.txt`, and publishes a CycloneDX SBOM. | `.github/workflows/ci.yml` |
| Other farmers' data | Every write names the owner in the SQL (`WHERE id = $1 AND farmer_id = $2`). Another farmer's id gets the same 404 as a missing one. Request bodies use strict schemas, so `farmer_id`, `status` or a client total is refused. Order totals are computed on the server. | IDOR and mass-assignment tests, same file |
| State changes | Lifecycle moves are conditional updates (`AND status = ANY(...)`). Twenty concurrent "sold" requests produce exactly one winner. | race tests, same file |
| Database | Parameterised queries only. Migrations run under a Postgres advisory lock and roll back on failure. | `backend/tests/pg/migrate.test.ts` |
| HTTP | 32 KB JSON limit (413), JSON 404s, security headers (with HSTS, so a browser that came over HTTPS once stays there), CORS allowlist without credentials on both services, request ids sanitised. The reader refuses a request over 33 MB (413) while it arrives, before it is held in memory. | `backend/tests/http.test.ts`, `ml/tests/test_api.py`, `ml/tests/test_http_guards.py` |
| Card photos | Read in memory and never written to disk or logged. The page scales a large photo down first, which leaves the camera's data block (with the place) on the phone; a photo that is already small goes out unchanged. 5 MB per image, 32 MB per PDF. Images over 40 MP are refused from the header before a full decode (decompression bombs). | `ml/tests/test_reader_e2e.py` hostile-file cases |
| Reader at run time | Opens no socket. A test patches every socket call to fail, then loads the models and reads a card. | `ml/tests/test_no_network.py` |

## Accepted risks

These are known and left as they are for a hackathon prototype. Each one says what would change it.

1. **The session token is in `localStorage`.** A script that runs in the page could read it. The
   React output is escaped and no page uses `dangerouslySetInnerHTML`. The nonce CSP stops injected
   markup from running script. `connect-src` and `img-src` stop a script from sending the token to
   another site, though navigating the page away still could. A stolen token also dies at
   sign-out, after 72 hours idle, or after 7 days. The fix is an `httpOnly`, `SameSite` cookie plus
   a CSRF token. That waits until the web app and the API share a site; on the free-host split
   (Vercel plus Render) they are cross-site.
2. **Step-up uses the same SMS.** Family members who can read the farmer's SMS can also pass the
   step-up check. A farmer-held PIN or passkey would close this (docs/security/README.md, G4).
3. **Guessing a code is possible, slowly.** One code allows 5 tries out of 10⁶ values, and a number
   can get 5 codes an hour. That is at most 25 guesses an hour: 2.5 × 10⁻⁵ per hour, or about 20%
   over a full year of nonstop guessing at one number. Every code also sends an SMS to the real
   owner. The fix, if the threat model grows: lock the number after N failed codes and alert.
4. **The per-IP cap is per process.** It lives in memory, so N API replicas allow N times the IP
   cap. The per-number caps above are in Postgres and hold across replicas. The fix is a shared
   store (Postgres or Redis) for the IP counter.
5. **Demo sign-in exists.** It is refused in production unless `ALLOW_DEMO_OTP=1`. When it is on, the
   sign-in page shows a banner with the numbers and the code, and `/auth/config` reports
   `demo: true`. Never enable it on a deployment that holds real farmers' data.
6. **The ML service has no authentication and no limit per caller.** Anyone who can reach it can post a
   photo and use CPU time. What is bounded is one request (5 MB for a photo, 32 MB for a PDF, 33 MB
   for the whole body, 30 s without a byte or 150 s in total) and all of them together (two cards are
   read at a time and 12 wait, uploads may hold 96 MB between them; beyond that the answer is
   `429 busy`). One caller can still take all of that. Put the service behind the same reverse proxy
   with a request rate limit before sharing a public URL. The legacy `/api/voice`
   endpoint spends paid API credit when both keys are set, and `/api/soil-report` does when cloud vision is
   selected, so leave `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` unset on any public deployment.
   `/api/soil-score` calls no paid service since ADR-0013.

## Not done

- No penetration test by a person. `scripts/dast/run.sh` attacks the running app with ZAP on every build
  ([docs/CLOUD_BUILD.md](docs/CLOUD_BUILD.md)); a scanner does not look for logic errors.
- The full list of open gaps against DPDP, CERT-In, the IT Rules, the E-Commerce Rules and OWASP
  ASVS 5.0 is in [docs/security/README.md](docs/security/README.md). No audit or certification
  exists.
