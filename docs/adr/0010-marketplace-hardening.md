# ADR-0010: Marketplace hardening: ownership rules, versioned migrations, real-Postgres tests

- Status: Proposed
- Date: 2026-12-04
- Decider: Gokul Rajasekar

## Context

PR #3 made listings and input orders work for the first time: until then their
SQL referenced columns that `schema.sql` never had, and the UI showed fake
listings. What still stands (Phase 1 audit and a re-read on 4 Dec 2026):

- Listings can be created but never edited, cancelled or marked sold, so the
  feed only grows.
- No check that a user acts only on their own listing or order (there is no
  route to act on one yet; adding routes without the check would open an IDOR).
- The schema is applied by hand from `schema.sql`; there is no migration
  history, so the OTP table (ADR-0009) has no safe way in.
- Validation is ad hoc per route; JSON bodies have no size limit; CORS allows
  every origin.
- The inputs catalogue is sample data and orders are drafts. That is honest
  and stays, with no supplier connected.

## Decision

1. **Ownership:** every route that reads or changes one listing or order loads
   it with `WHERE id = $1 AND farmer_id = $2` (the caller's user id from the
   token). A missing row and someone else's row both answer 404, so ids can't
   be probed.
2. **Listing lifecycle:** `ACTIVE → PENDING_SALE → SOLD` and `ACTIVE |
   PENDING_SALE → CANCELLED`, enforced in one function and in SQL (`UPDATE …
   WHERE status = ANY($allowed)`), so two concurrent requests can't both win.
   Sold and cancelled listings leave the public feed. A farmer can list their
   own listings, edit quantity and price while `ACTIVE`, and cancel.
3. **Orders:** a farmer can list and cancel their own draft orders. Totals are
   computed on the server from the catalogue, never taken from the client.
4. **Validation:** one small schema per route body (zod, MIT), with limits
   (crop name ≤ 100 characters, quantity 0 < q ≤ 1,000,000 kg, price
   0 < p ≤ 100,000 ₹/kg, whole-number order quantities 1–1000). Unknown fields
   are rejected. JSON bodies are capped at 32 KB.
5. **Migrations:** numbered SQL files in `backend/migrations/` applied in order
   by a 60-line runner (`npm run migrate`) that records each in a
   `schema_migrations` table inside a transaction. `0001` is today's
   `schema.sql`; `0002` adds `otp_challenges` and the listing indexes.
   `schema.sql` becomes generated documentation.
6. **HTTP hygiene:** CORS limited to `CORS_ORIGINS` (default: the app's own
   origin), security headers (`X-Content-Type-Options`, `Referrer-Policy`,
   `X-Frame-Options`), no stack traces in error bodies, a request id in every
   log line.
7. **Tests:** the existing Jest unit tests stay (mocked DB) and the Postgres
   smoke test grows to cover ownership (user B gets 404 on user A's listing),
   every allowed and refused status transition, a concurrent double-sell, and
   validation refusals. CI runs it against `postgres:16`.

## Alternatives considered

- **An ORM (Prisma, TypeORM).** Rejected: a second schema language and a large
  dependency for seven tables; parameterised SQL is already in place.
- **Row-level security in Postgres.** Sound, but needs a per-request database
  role and connection setup; the `farmer_id` predicate is enough at this size
  and is tested.
- **A migration library (node-pg-migrate, Knex).** Reasonable; the runner we
  need is small enough that one more dependency isn't worth it.

## Consequences

- Existing databases need `npm run migrate` once; the runner detects a
  database created from the old `schema.sql` and marks `0001` as applied.
- Buyers, payments, escrow and transport stay out of scope: the
  `transactions` table remains unused, and no screen suggests otherwise.

## How we will know it worked

- The Postgres test proves the ownership, lifecycle and concurrency rules
  above, in CI.
- `scripts/check_claims.py` still finds no claim of payments, suppliers or
  delivery.
