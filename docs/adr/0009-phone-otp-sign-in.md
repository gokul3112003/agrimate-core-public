# ADR-0009: Phone OTP sign-in through MSG91 behind a provider switch, with a labelled demo mode

- Status: Proposed
- Date: 2026-12-04
- Decider: Gokul Rajasekar (SMS route chosen on the decision card, 4 Dec 2026)

## Context

Farmers sign in with a phone number; most have no email and many share a
phone. The March code generated an OTP into an in-memory map, printed it to the
server log and never sent an SMS. It is lost on restart, is not shared between
instances, and has no resend cooldown or per-number limit.

Sending real SMS in India is never free (checked 3 Dec 2026):

- TRAI's TCCCPR 2018 rules require every commercial SMS, OTPs included, to come
  from a registered Principal Entity with an approved header and template on
  the DLT portal. The aggregator's own registration does not replace yours.
  Registration costs about ₹5,900 once and needs a company PAN plus a
  Certificate of Incorporation or GST certificate; allow about two weeks for
  entity, header and template approval.
  ([productgrowth.in](https://productgrowth.in/insights/consumer/sms-dlt-registration-india/),
  [SignOps](https://signops.dev/blog/sms-otp-cost-india/))
- Aggregators: MSG91 about ₹0.25 per OTP in small packs, ₹0.16 at volume
  (before GST); Gupshup and Kaleyra are similar.
- Firebase Phone Auth needs the Blaze plan and costs about $0.07 per SMS to
  India; the Spark plan cannot send them since September 2024
  ([SuperTokens](https://supertokens.com/blog/firebase-pricing)).

## Decision

1. **One `SmsProvider` interface** in the backend with two implementations:
   - `msg91`: sends **our** code through MSG91's SendOTP API using a
     DLT-approved template. Configured by `SMS_PROVIDER=msg91`,
     `MSG91_AUTH_KEY` and `MSG91_TEMPLATE_ID`; the server refuses to start in
     that mode if either is missing.
   - `demo`: sends nothing. Only numbers listed in `OTP_DEMO_NUMBERS` can sign
     in, with the code in `OTP_DEMO_CODE`. Every response in demo mode carries
     `"demo": true` and the sign-in screen shows a "Demo sign-in, no SMS sent"
     banner. In production (`NODE_ENV=production`) demo mode is refused unless
     `ALLOW_DEMO_OTP=1` is set explicitly, for hackathon demo deployments.
   - With no provider configured, `/auth/send-otp` answers 503 "SMS is not
     configured" in production; in development it logs the code (the March
     behaviour), clearly marked `[DEV]`.
2. **Challenges live in Postgres** (`otp_challenges`), not in memory: phone
   (E.164), SHA-256 of the code with a server-side pepper, expiry, attempts,
   created time. Codes are 6 digits from `crypto.randomInt`, valid 5 minutes,
   5 wrong tries burn the challenge, a new code for the same number needs 30
   seconds, and one number gets at most 5 codes per hour. Comparison is
   constant-time on the hashes.
3. **Phone numbers are normalised** to `+91` plus 10 digits starting 6–9;
   anything else is rejected with a clear message. Other countries are out of
   scope.
4. **Tokens:** a signed JWT (HS256, `JWT_SECRET` ≥ 32 characters, refused at
   start-up otherwise in production) valid 7 days, sent as a Bearer header. The
   app keeps it in `localStorage`; the residual XSS risk is accepted for now
   and written down in `SECURITY.md`. Sign-out clears it on the device.
5. **Rate limits:** the existing per-IP limiter stays for the whole API; the
   auth routes get a stricter one (10 requests per 15 minutes per IP).

## Alternatives considered

- **Firebase Phone Auth.** No DLT paperwork, but needs a billing account at
  about ₹6 per SMS (25× MSG91) and moves sign-in into Firebase's client SDK
  and reCAPTCHA. Not chosen.
- **Demo mode only.** Free, but leaves no path to real users. The switch costs
  little more.
- **MSG91 generates and verifies the code itself.** Fewer lines, but the demo
  and development paths would then behave differently from production, and
  every test would need MSG91. We generate and verify; MSG91 only delivers.
- **Keep the in-memory store.** Fails on restart and with two instances.

## Consequences

- Real sign-in needs owner action: DLT registration, an approved template
  containing the OTP variable, MSG91 credits. Until then, deployments run in
  demo mode and say so on screen.
- A new table and a migration (ADR-0010 covers migrations).
- Tests cover the demo provider and a fake MSG91 transport; CI never calls
  MSG91.

## How we will know it worked

- With `SMS_PROVIDER=demo`, a fresh `docker compose up` lets a demo number sign
  in, and a non-demo number gets a clear refusal.
- Backend tests prove: expiry, the 5-try limit, the 30-second resend gap, the
  hourly cap, a restart in the middle of a challenge (state survives in
  Postgres), and that production refuses demo mode without `ALLOW_DEMO_OTP=1`.
