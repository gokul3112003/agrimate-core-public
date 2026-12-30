# Security and privacy: standards map

> **Read this first.** No audit, certification or legal opinion exists for AGRIMATE. This page maps
> each control in the code to the clause it answers, so that a reviewer, an auditor or a lawyer can
> check it, and lists what is still missing. It is not a certificate. Laws were checked against
> official or primary sources on 8 December 2026. Where only a secondary source was found, the
> entry says so.

Related pages:

- [threat-model.md](threat-model.md): STRIDE, per component.
- [privacy-and-retention.md](privacy-and-retention.md): what is kept, why, for how long, and how it
  is deleted.
- [incident-response.md](incident-response.md): breach and incident steps, with the Indian
  reporting clocks.
- [ADR-0011](../adr/0011-privacy-rights-and-sessions.md): the design decisions.
- [SECURITY.md](../../SECURITY.md): controls, tests and accepted risks.

## What AGRIMATE holds

AGRIMATE holds these items of personal data:

- mobile number;
- name, language, village, district and state, if entered;
- produce listings and draft input orders;
- farms, crops and sensors;
- sign-in records: sessions, code records and security events;
- consent records.

It does **not** keep Soil Health Card photos. They are read in memory and dropped. It also holds no
passwords, location, payment data or health data. So none of the classes in the IT (SPDI) Rules 2011
r.3 applies; that rule set stays in force under IT Act s.43A until DPDP Act s.44(2) commences.

## India

### Digital Personal Data Protection Act 2023 and DPDP Rules 2025 (G.S.R. 846(E), 13 Nov 2025)

Commencement, under Rule 1:

- The Board and the institutional rules started on 13 Nov 2025.
- Consent Manager registration started on 13 Nov 2026.
- **The Data Fiduciary duties below start on 13 May 2027.**
- Being a startup gives no automatic exemption. A s.17(3) notification would be needed, and none
  covers AGRIMATE.

| Clause | What the app does | Where |
|---|---|---|
| s.5, Rule 3: notice before consent; itemised data, purposes, how to withdraw, how to complain | `/privacy` lists each item with its purpose and retention, plus processors, rights, grievance contact and the Board. Its version is shown and stored. | `frontend/src/app/privacy/page.tsx` |
| s.5(3): notice in English or any Eighth Schedule language | **Gap G1**: English only. | — |
| s.6(1): consent by a clear affirmative action, one purpose per item | Unticked box. Send code is disabled until it is ticked. The API refuses sign-in without `noticeVersion` and `adult: true`. | `backend/src/auth.ts`, `sign-in/page.tsx` |
| s.6(4): withdrawal as easy as consent | One step plus typing `DELETE` on the Account page. | `backend/src/me.ts` |
| s.6(10): the fiduciary must prove consent | `consents` table: version, adult flag, time. | migration `0003` |
| s.8(5), Rule 6(1): reasonable security safeguards | Hashed codes; session checks; step-up; strict CSP; parameterised SQL; security log; dependency audit in CI. See [SECURITY.md](../../SECURITY.md). | — |
| Rule 6(1)(e): keep logs one year | `audit_events`, sessions and code records are kept 365 days, then purged. | `backend/src/purge.ts` |
| s.8(6), Rule 7: tell the Board and every affected person without delay; detailed report within 72 h | Runbook written; **not drilled (G6)**. | [incident-response.md](incident-response.md) |
| s.8(7), s.12(3): erase on withdrawal or request | One SQL statement. Only records a rule names are sealed for 365 days. | `retainedOnErasure()` in `me.ts` |
| Rule 8(3): keep personal data, traffic data and logs of processing one year from processing | Sealed copy plus logs, 365 days from erasure. That is at least one year from every processing event. | `retention_holds` |
| Rule 8(1)–(2), Third Schedule: erase after 3 years of inactivity | Applies to e-commerce entities with at least 2 crore registered users in India. **Not applicable** at pilot scale. | — |
| s.9, Rule 10: no child's data without verifiable parental consent | Adults only, by self-declaration. **Gap G2**: no age assurance. | — |
| s.11: summary of data and of whom it was shared with | JSON export names the SMS processor, purposes and what is public. | `GET /api/me/data` |
| s.12(1)–(2): correction and completion | Strict-schema `PATCH /api/me`. | `me.ts` |
| s.13, s.8(9), Rule 9: grievance contact and redress | The API will not start with real SMS unless `PRIVACY_CONTACT_EMAIL` and `GRIEVANCE_OFFICER_NAME` are set. They are shown on `/privacy`. **G5**: no ticketing. | `backend/src/privacy.ts` |
| s.14, Rule 14: nomination | By writing to the contact. **G5**: not in the app. | — |

### CERT-In Directions under IT Act s.70B(6), 28 Apr 2022

| Direction | What it needs | Status |
|---|---|---|
| (i) Clock sync | Sync to NIC or NPL NTP servers, or traceable to them. | Host setting; see [DEPLOYMENT.md](../../DEPLOYMENT.md). **G7** |
| (ii) Reporting | Report listed incidents, including data breaches, to CERT-In within **6 hours** of noticing them. | Runbook. **G6**: no point of contact registered yet. |
| (iv) Logs | Keep ICT system logs securely for a rolling **180 days**, within Indian jurisdiction. | The app keeps its own security events 365 days. Host, proxy and database logs depend on the host. **G7** |

### IT Act 2000 and IT (Intermediary Guidelines and Digital Media Ethics Code) Rules 2021

The produce listings are third-party content that AGRIMATE hosts. That makes AGRIMATE an
intermediary for them (IT Act s.2(1)(w)).

The relevant amendments:

- G.S.R. 139(E), 25 Feb 2021: the original rules.
- G.S.R. 794(E), 28 Oct 2022.
- The 2026 amendment, in force 20 Feb 2026. Its grievance clocks come from a law-firm summary; the
  gazette text was not read.

| Rule | Requirement | Status |
|---|---|---|
| 3(2)(a) | Publish the grievance officer's name and contact. Acknowledge a complaint in **24 h**. Resolve it in **7 days**, down from 15 since 2026. Resolve complaints about unlawful content in **36 h**, and intimate-imagery or impersonation complaints in **2 h**. | Name and contact are published. The notice promises 24 h and 7 days. **G5**: no ticket queue or clocks in software. |
| 3(1)(h) | Keep registration information for 180 days after an account is cancelled. | Covered: the sealed copy is kept 365 days. |
| 3(1)(b), (c) | Terms of use and a privacy policy, and the user told of them. | The privacy notice exists. **G11**: no terms of use. |

### Consumer Protection (E-Commerce) Rules 2020 (G.S.R. 462(E), 23 Jul 2020)

A platform that facilitates sales between buyers and sellers is a "marketplace e-commerce entity"
(r.3(1)(g)). Produce listings that lead to sales put AGRIMATE in that category once it is offered
to the public. The rules also apply to all e-commerce entities, not only marketplaces (r.2). None of
this is built yet (**G11**), and all of it is needed before a public marketplace pilot.

Required now:

- A grievance officer, displayed, who acknowledges in **48 h**, redresses in **1 month**, and gives
  each complaint a ticket number: r.4(4)–(5) and r.5(3)(b).
- Seller details before purchase (name, address, customer care number, ratings): r.5(3)(a).
- Return and refund information: r.5(3)(c).
- An explanation of the main ranking parameters: r.5(3)(f).

Required from **1 Jan 2027**, by the amendment in G.S.R. 789(E) of 9 Sep 2026:

- Give the complainant a copy of the recorded complaint.
- Join the National Consumer Helpline convergence process.
- Run an annual dark-pattern self-audit and display its certificate.
- Make wider seller disclosures.

### Farm inputs (fertiliser, seed, pesticide)

Input orders are **drafts**: no supplier is connected, and nothing is sent or charged. The catalogue
includes a pesticide (neem oil). Before any supplier is connected (**G12**):

- **Insecticides:** an e-commerce entity must verify that the seller's licence, issued by the State
  Licensing Officer, is valid before selling through it. This is r.10E of the Insecticides Rules
  1971, inserted by the Insecticides (Second Amendment) Rules 2022 (G.S.R. 846(E), 25 Nov 2022).
  From 15 Sep 2026, licences are issued only through a digital portal (Insecticides (Amendment)
  Rules 2026, G.S.R. 493(E); secondary source).
- **Fertiliser:** every seller needs an authorisation from the State's notified authority under the
  Fertiliser (Control) Order 1985. A listing that offers fertiliser for sale must show the
  guaranteed nutrient content.
- **Seed:** the Seeds (Control) Order 1983 requires a dealer licence. Whether it covers a
  non-stocking order platform was not checked.
- What to build: store each supplier's licence number and expiry, show them on the product, and
  refuse orders for an expired licence.

### TRAI TCCCPR 2018 (SMS)

Every OTP SMS must come from a DLT-registered entity with an approved header and template. See
[ADR-0009](../adr/0009-phone-otp-sign-in.md). Real SMS stays off until that registration is done.

## OWASP ASVS 5.0.0

The target is Level 1, plus the Level 2 items that are cheap to do. This table maps chapters to
evidence; it is not a verification.

| Chapter | State | Evidence or gap |
|---|---|---|
| V1 Encoding and Sanitization | React escapes output. No `dangerouslySetInnerHTML`. SQL is parameterised. Log lines are JSON-encoded. | `backend/tests/pg/attack.test.ts` (hostile text stays data) |
| V2 Validation and Business Logic | Strict zod schemas refuse unknown fields. Prices are computed on the server. State changes are conditional updates. | race and mass-assignment tests |
| V3 Web Frontend Security | Nonce CSP with `strict-dynamic`; no `unsafe-inline` or `unsafe-eval`. `connect-src` allows only the API and ML. `frame-ancestors 'none'`, nosniff, COOP, Permissions-Policy. The reader sends its own CSP, nosniff, frame and referrer headers. The browser test fails on any CSP violation. | `frontend/src/proxy.ts`, `lib/csp.ts`, `e2e/smoke.cjs` |
| V4 API and Web Service | CORS allowlist without credentials. 32 KB JSON limit; 33 MB for a request to the reader. JSON 404s. `Cache-Control: no-store` on auth and account routes and on every plan. | `backend/tests/http.test.ts`, `ml/tests/test_http_guards.py` |
| V5 File Handling | Card photos are size- and pixel-capped, read in memory and never stored. | `ml/tests/test_reader_e2e.py` |
| V6 Authentication | 6-digit CSPRNG code, valid 5 min. Only its peppered SHA-256 is stored. 5 attempts, counted atomically. Single use. A new code voids older ones. Per-number limits are in Postgres, the per-IP limit in memory. **SMS is the only factor (6.3.3 at L2, G4).** | `otp.ts`, `attack.test.ts` |
| V7 Session Management | Server-side rows; 7-day absolute and 72-hour idle limits; cap of 10; revocation that takes effect at once; deletion ends every session; users see and end their own sessions; step-up before ending other devices (7.5.2). | `auth.test.ts`, `stepup.test.ts`, `pg/privacy.test.ts` |
| V8 Authorization | The owner is in every write's `WHERE` clause. A foreign id gets 404. A session id is bound to its user. **The ML service has no authentication (G9).** | IDOR tests |
| V9 Self-contained Tokens | HS256 is pinned on verify. Secret of at least 32 characters in production. `sid` is required, and the server-side row is the source of truth. | `auth.test.ts` |
| V10 OAuth and OIDC | Not used. | — |
| V11 Cryptography | Node `crypto` only: `randomInt`, SHA-256, HMAC-SHA256, constant-time compare. | `otp.ts`, `audit.ts` |
| V12 Secure Communication | TLS comes from the host (Render, Vercel or a reverse proxy). Plain HTTP is local only. | [DEPLOYMENT.md](../../DEPLOYMENT.md) |
| V13 Configuration | Production refuses to start with a weak secret, demo mode without the explicit flag, real SMS without a grievance contact, logs kept under a year, or malformed timeouts. `x-powered-by` is off. | `index.ts`, `privacy.test.ts` |
| V14 Data Protection | Data inventory and retention schedule. No-store on personal data. Erasure, export and purge exist. Card photos are not stored. **The token is in `localStorage` (G3).** | [privacy-and-retention.md](privacy-and-retention.md) |
| V15 Secure Coding and Architecture | Dependency audit gate (high or critical fails) for npm production deps and pip. CycloneDX SBOM in CI. Pinned Next.js. | `.github/workflows/ci.yml` |
| V16 Security Logging and Error Handling | Security events in a table and on stdout, with no phone numbers or codes. Errors are generic to the client. **No off-host append-only sink and no alerting (G7).** | `audit.ts` |
| V17 WebRTC | Not used. | — |

**OWASP MASVS** does not apply: there is no native mobile app, only a web app.

## ISO/IEC 27001:2022 Annex A

These controls are designed in line with Annex A. No ISMS exists and nothing has been audited.

| Control | Where |
|---|---|
| 5.24–5.28 Incident management | [incident-response.md](incident-response.md) (not yet drilled) |
| 5.34 Privacy and protection of PII | This page; [privacy-and-retention.md](privacy-and-retention.md) |
| 8.5 Secure authentication | V6 and V7 above |
| 8.8 Management of technical vulnerabilities | CI `deps-audit` job; SBOM |
| 8.10 Information deletion | Erasure and the purge job |
| 8.15 Logging; 8.16 Monitoring | `audit_events`; **G7**: no monitoring |
| 8.17 Clock synchronisation | Host NTP; **G7** |
| 8.24 Use of cryptography | V11 above |
| 8.25–8.29 Secure development and testing | ADRs; 300+ automated tests; the claims gate rejects unsupported security and compliance claims |
| 8.13 Information backup | Encrypted backup, restore and drill scripts (`scripts/db`). **G13**: not scheduled on any host |

## Open gaps

| # | Gap | What closes it | Before |
|---|---|---|---|
| G1 | The notice is in English only (DPDP s.5(3)). | Tamil and Hindi notices, reviewed by named native speakers (ADR-0008), and a language picker on sign-in. | 13 May 2027 |
| G2 | Age is self-declared. There is no route for verifiable parental consent (s.9, Rule 10). | Age assurance at enrolment, such as a DigiLocker age token, or block children explicitly. | 13 May 2027 |
| G3 | The session token is in `localStorage`. Injected script that runs can still navigate the page to send data out; CSP `connect-src` and `img-src` don't cover navigation. | An `httpOnly`, `SameSite` cookie once the web app and the API share a site. | public launch |
| G4 | Step-up uses the same SMS, so family members who can read the farmer's SMS can pass it. | A farmer-held PIN or passkey, with a recovery path. | real pilot |
| G5 | Grievances: no ticket numbers, no acknowledge or resolve clocks, no nomination flow, and no per-recipient sharing history in the export. | A small complaints table with ticket numbers and clocks of 24 h, 7 days (IT Rules) and 48 h, 1 month (E-Commerce Rules); a nomination form. | real pilot |
| G6 | Breach response is written but not drilled. No CERT-In point of contact is registered. | Register the point of contact; run one tabletop drill with the 6-hour and 72-hour clocks. | real pilot |
| G7 | Logs are on stdout only. 180-day host logs, an append-only sink, NTP sync and alerting depend on the host. The app's database user can write `audit_events`. | Ship logs to an append-only store in India; alert on failed sign-in spikes and audit-write failures; separate database roles. | real pilot |
| G8 | The per-IP rate limit is per process. | A shared counter in Postgres or Redis. | more than one replica |
| G9 | The ML service has no authentication. | Private network or reverse-proxy rate limit; a service token from the API. | public URL |
| G10 | The optional cloud reader and `/api/voice` send data to Anthropic or OpenAI. | Keep them off. Turning one on needs a notice update (processor, cross-border transfer) and its own consent. | turning them on |
| G11 | E-Commerce Rules items (seller details, ranking, dark-pattern audit, helpline) and terms of use. | Build them before the public marketplace. | public marketplace |
| G12 | Supplier licences are not stored or checked. | Licence number and expiry per supplier; refuse orders on an expired licence. | connecting a supplier |
| G13 | The backup job is not scheduled anywhere, because nothing is deployed. The scripts and the restore are tested (`scripts/db/restore_drill.sh`). | Schedule `backup.sh` daily, copy the files to a second machine in India, and run one restore there (DEPLOYMENT.md). | real pilot |
| G14 | No penetration test. ZAP attacks the running app on every build (`scripts/dast/run.sh`), but a scanner finds no logic errors. | An external pentest before launch. | public launch |
| G15 | A row in `transactions` blocks erasure (409). No route writes that table yet. | A settlement path that keeps only the sale record. | payments |
