# Threat model (STRIDE)

Scope: the compose stack (web app, API, Postgres, ML service) and the SMS gateway. The farmer's
phone is often shared with family members. Last reviewed: 8 Dec 2026, after an external red-team
review of the session, consent and erasure design.

```
 farmer's phone (browser) ──HTTPS──► web (Next.js) ──► static pages and scripts, per-request CSP nonce
          │                                       
          ├──HTTPS + Bearer JWT──► API (Express) ──► Postgres (users, sessions, consents,
          │                            │               listings, orders, audit_events, retention_holds)
          │                            └──► SMS gateway (MSG91, DLT template): phone number + code
          └──HTTPS──► ML service (FastAPI): card photo, read in memory, never stored
```

## Assets

| Asset | Why it matters |
|---|---|
| Phone number | The only identifier; reused across services; a recycled number reaches a new person. |
| Session token | Whoever holds it acts as the farmer until it is revoked or expires. |
| Listings, orders, farm data | A farmer's business; prices and quantities are commercially sensitive. |
| Security log | Evidence for a breach investigation and for DPDP Rule 6(1)(e) and CERT-In. |
| Sealed copies of erased accounts | Personal data kept by law; must not be readable by the app. |
| `JWT_SECRET`, `OTP_PEPPER` | Leaking either lets an attacker forge sessions or test candidate codes and phone pseudonyms. |

## Threats and controls

| STRIDE | Threat | Control (test) | Residual |
|---|---|---|---|
| S | Guess a sign-in code | 5 attempts per code, counted by one conditional `UPDATE`; 5 codes per hour per number; 30 s gap; 10 auth calls per 15 min per IP (`attack.test.ts`: 30 parallel guesses spend at most 5) | About 25 guesses per hour per number (SECURITY.md risk 3) |
| S | Forge or replay a token | HS256 pinned; `sid` required; the session row is checked on every request; revoked, idle and expired rows refused (`auth.test.ts`) | A stolen live token works until sign-out, 72 h idle or 7 days |
| S | Someone with the farmer's unlocked phone downloads, deletes or signs other devices out | Step-up: a fresh code within 10 minutes (`stepup.test.ts`) | A family member who reads the same SMS can pass (G4) |
| S | Step-up code aimed at another number | The number comes from the database, never the request (`stepup.test.ts`) | — |
| T | Change another farmer's listing or order | Owner in every `WHERE`; foreign id = 404 (IDOR tests) | — |
| T | Mass assignment (`farmer_id`, `status`, totals) | Strict schemas; server-side totals | — |
| T | Tamper with the security log | No route writes or reads it; DB errors are logged | The app's DB user can still write it (G7) |
| R | Farmer denies consenting or deleting | `consents` row; `consent_given`, `account_erased` events with session and request ids | — |
| I | Read another farmer's data | Ownership checks; export only for the session's own user | — |
| I | Token theft by injected script | Escaped React output; nonce CSP without `unsafe-inline`; `connect-src` and `img-src` limited to own origins (browser test fails on any violation) | Navigation-based exfiltration; token in `localStorage` (G3) |
| I | The browser sends the profile form by itself before the page's script runs, with name, village and district in the address | The form is off until the script runs (`frontend/e2e/slow-network.cjs`) | — |
| I | Export left on a shared phone | Step-up before export; the app tells the farmer to delete the file | The file stays in Downloads until deleted |
| I | Phone numbers in logs | Never logged; failed sign-ins carry a 64-bit HMAC pseudonym | If `OTP_PEPPER` leaks, a pseudonym can be matched against the ~10⁹ Indian mobile numbers |
| I | Recycled number inherits old data | Erasure deletes the user row; a new sign-in makes a new, empty account (`pg/privacy.test.ts`) | An account that is never deleted stays with the number (see G5) |
| I | Cloud vision sees a card | Off by default; offline reader opens no socket (`test_no_network.py`) | Turning it on needs a notice update (G10) |
| D | SMS pumping (codes to many numbers at our cost) | Per-IP and per-number limits; DLT template | Per-IP limit is per process (G8) |
| D | One caller floods the API | 300 calls per 15 min per IP; an IPv6 line counts as one caller by its /64 (`http.test.ts`) | The count is per process; many callers together need a limit in front of the app |
| E | A crafted body reaches Next's decoder for server functions, which listens on every page | The website answers only GET and HEAD; everything else gets 405 before Next handles it (`frontend/src/proxy.ts`, `frontend/e2e/surface.cjs`) | A hole in how Next handles a GET |
| D | Odd input ends in a server error | Refused as the caller's mistake: characters and dates that PostgreSQL cannot hold, values that round to 0, unknown charsets, broken compression and paths (`http.test.ts`, `marketplace.test.ts`); the ZAP scan fails on any error 500 | — |
| D | Heavy photos | Size and pixel caps before decode | ML service has no auth (G9) |
| E | Farmer acts as admin | Role from the server; no admin routes exist | — |
| E | Session survives account deletion | `ON DELETE CASCADE` on sessions; revocation after delete (`me.test.ts`) | — |

## Out of scope

- A compromised phone: malware or a rooted device.
- A compromised host or database administrator.
- SIM swap. Mitigation would be a second factor (G4).
