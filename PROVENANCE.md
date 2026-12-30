# Provenance

## Public edition

This edition starts from the 28 December 2026 AgriMate Core source snapshot. Earlier commits,
working branches, pull requests and build logs remain in the private development repository.
The public edition omits personal workstation paths and replaces benchmark host names with
generic labels. Benchmark results and application logic are unchanged. Container source labels
and the Cloud Build example point to the public repository.

## Earlier development

AgriMate Core was derived from AGRIMATE on 1 December 2026. The notes below describe
cleanup work performed in the development repository before this public snapshot.

## Removed from the earlier history

- `backend/node_modules/` (8,700+ files)
- Python bytecode (`__pycache__/`, `*.pyc`)
- `backend/.env` and `ml/.env`. They held local-development placeholder
  values, but `.env` files never belong in git. `.env.example` files replace them.

## Changes on top

- `backend/src/middleware/rateLimiter.ts`: the cleanup timer calls `.unref()`,
  so Node and jest exit cleanly.
- `package-lock.json` added for backend and frontend so `npm ci` installs are reproducible.
- Frontend: the production build was broken upstream because `next.config.js`
  required `next-pwa`, which wasn't installed. That file is removed and the
  default `next.config.ts` is used. The PWA service worker is therefore off;
  re-adding it (for example with Serwist) is a separate task.
- Other frontend bugs that stopped the build:
  - `inputs`, `marketplace` and `soil-report` imported
    `'../i18n/LanguageContext'` from one folder too deep (now `'../../i18n/…'`).
  - `globals.css` used Tailwind v3 directives on Tailwind v4, so no utility
    classes were generated (now `@import "tailwindcss";`).
  - `~offline/page.tsx` used `onClick` without `'use client'`, which broke prerendering.
  - `app/page.tsx` used `useEffect` without importing it.
- Frontend lint fixes: two functions were used before being declared, nav links
  use `next/link`, and `catch (err: any)` is properly typed. Three effects
  (two on-mount fetches and two `localStorage` restores, across four places)
  carry justified lint exceptions. `npm run lint` reports 0 errors and
  `next build` prerenders all six routes.
- CI: Node 22, `npm ci`, backend tests and build, frontend lint and build,
  and an ml install plus compile check. No `|| true` masking failures.
- `LICENSE`, `SECURITY.md`, `.editorconfig`, `.gitattributes`.

## Landmine cleanup (branch `cleanup/landmines`, 2026-12-03)

- Marketplace and order SQL used columns that are not in `backend/schema.sql`
  (`seller_id`, `crop_id`, `user_id`, `buyer_id`, `contract_terms`), so every real
  query failed and the UI fell back to made-up listings and fake "order confirmed"
  screens. The SQL now matches the schema; a CI job runs the routes against Postgres 16.
- `DATABASE_URL` (used by `.env.example` and DEPLOYMENT.md) was ignored by `db.ts`.
- No hardcoded JWT secret fallback; the OTP uses `crypto.randomInt`, expires after
  5 minutes and allows 5 guesses; no "OTP sent" claim without an SMS provider.
- Voice endpoints return 503 without API keys instead of mock text and dummy audio.
- Modals on the marketplace and inputs pages were unclickable under Tailwind v4
  (the backdrop sat above the dialog). Fixed with `relative` and `bg-gray-500/75`.
- `scripts/check_claims.py` blocks unsupported accuracy, offline, supplier and
  "mock" claims in user-facing text and app code.
