# Architecture Decision Records

Each file records one decision: the context, what was decided, the options we
turned down, and what follows from it. A decision is **Accepted** once its pull
request is merged into `main`. To change a decision, write a new ADR that
supersedes the old one. Old ADRs are never deleted.

| # | Decision | Status |
|---|---|---|
| [0001](0001-product-scope.md) | Agrimate is a farmer app led by Soil-Card-to-Bags; the marketplace stays and is hardened | Proposed |
| [0002](0002-offline-card-reader.md) | Offline OCR + label-anchored parser reads the card; cloud vision is optional and off | Proposed |
| [0003](0003-reader-evaluation-protocol.md) | Reader quality = per-field accuracy and silent-error rate, synthetic for CI, real cards for claims | Proposed |
| [0004](0004-dose-engine-rules.md) | The dose engine uses only published STCR equations and refuses outside them | Proposed |
| [0005](0005-runtime-and-packaging.md) | One compose command for the whole app; the soil feature also runs alone and offline | Proposed |
| [0006](0006-shared-core-and-benchmarks.md) | Vendor `chakra-edge-core`; follow the portfolio benchmark protocol | Proposed |
| [0007](0007-llm-and-data-policy.md) | No LLM in the default path; photos are never stored | Proposed |
| [0008](0008-language-and-licence.md) | Farmer-facing text needs a named native reviewer; permissive dependencies only | Proposed |
| [0009](0009-phone-otp-sign-in.md) | Phone OTP sign-in through MSG91 behind a provider switch, with a labelled demo mode | Proposed |
| [0010](0010-marketplace-hardening.md) | Marketplace hardening: ownership rules, versioned migrations, real-Postgres tests | Proposed |
| [0011](0011-privacy-rights-and-sessions.md) | Server-side sessions, step-up before risky actions, recorded consent, data rights, security log, strict CSP (DPDP Rules 2025, ASVS 5.0 V7) | Proposed |
| [0012](0012-recorded-soil-card-demo.md) | One-command recorded soil-card demo, checked against the card labels | Proposed |
| [0013](0013-keyless-endpoints.md) | Legacy ML endpoints work without paid keys, fail with stable codes, deterministic rating-class index | Proposed |

Portfolio-wide decisions live in `Gokzz-glitch/chakra-gi`: ADR-0002 (no number
without an evaluation file), ADR-0005 (no Ultralytics in shipped code),
ADR-0008 (shared `chakra-edge-core`) and ADR-0009 (benchmark protocol). This
repo follows them and does not restate them.

## Template

```markdown
# ADR-NNNN: <decision in one line>

- Status: Proposed | Accepted | Superseded by ADR-XXXX
- Date: YYYY-MM-DD
- Decider: <name>

## Context
## Decision
## Alternatives considered
## Consequences
## How we will know it worked
```
