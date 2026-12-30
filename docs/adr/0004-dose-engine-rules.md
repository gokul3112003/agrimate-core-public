# ADR-0004: The dose engine uses only published STCR equations and refuses outside them

- Status: Proposed
- Date: 2026-12-04
- Decider: Gokul Rajasekar

## Context

The engine (`ml/app/soil/dose.py`, `profiles.py`) already works this way; this
ADR makes the rules binding so they survive new crops and new contributors.

It applies TNAU soil-test crop-response (STCR) equations of the form
F = a·T − b·S (T = yield target in q/ha, S = soil available nutrient in kg/ha,
P and K elemental), from ICAR-IISS *Four Decades of STCR Research*, Tamil Nadu
rice, printed pp. 32–40. Units and coefficients were confirmed by reproducing the
printed ready-reckoner tables of all nine profiles, 96 rows, within ±1 kg/ha
(`tests/test_dose.py`). One printed cell of 288 disagrees with the equation above it
(p. 35, P2O5 at SP 22: 56 printed, 59.6 calculated) and is recorded there as a misprint. Conversion to
products uses DAP (18-46-0, 50 kg bag), urea (46% N, 45 kg bag) and MOP
(60% K2O, 50 kg bag).

The questions a reviewer will ask: why trust this over the card's printed
recommendation, how does it generalise beyond nine profiles, and who is liable
for a wrong dose.

## Decision

1. **Only published equations.** Every coefficient cites a source document and
   printed page. No fitted, interpolated or "similar crop" coefficients.
2. **Adding a crop or state** needs, in one PR: the source page, the equation
   transcribed with units, and at least three printed rows (ready-reckoner or
   worked example) reproduced by a test within ±1 kg/ha. Without printed rows
   to check the units against, the profile is not added.
3. **Refusal rules (existing behaviour, now required):**
   - yield target above the profile's tested target → question, no plan;
   - any soil value missing, unreadable, unitless or implausible → question;
   - a typed answer without a label takes the basis of the card's own row, so
     47.5 typed for an unreadable "P2O5" row is P2O5 and not P. The question
     names the basis. A label sent with the answer wins;
   - when the card's words do not settle whether a number is P or P2O5 (K or K2O),
     no plan: the question leaves the basis open and the farmer chooses it. That is
     the case for a formula read by half ("P2", "2O5"), for "phosphate" and "potash"
     without a formula, for a label read below the confidence limit and for a row
     that was not found on the card. Without a card the form's own basis applies;
   - a typed answer without a unit takes the unit of the card's own row. When the
     card does not settle it (the unit is stained too, or the row is printed twice
     with different units) the farmer is asked for it, and kg/ha is never assumed.
     Without a card the form's own unit, kg/ha, applies;
   - a number that is not finite, or below zero → question. `confirmed` accepts
     an unusual value, never an impossible one;
   - soil value outside the equation's tested range → plan with a visible warning;
   - P2O5 never below 50% of the blanket dose, as in the source's tables.
4. **Every plan shows:** the source and page, the disclaimer that it does not
   replace the agriculture officer's advice, and the line "Show this plan to
   your agriculture officer or KVK before buying." N and K split schedules are
   referred to TNAU, not computed.
5. **Agreement table.** Phase 4 adds, for each real card that prints a
   recommendation, the card's printed N–P2O5–K2O beside the engine's, so
   disagreement is visible, not hidden. A large disagreement is investigated,
   not tuned away.
6. The engine stays deterministic and LLM-free (ADR-0007). `ENGINE_VERSION`
   changes whenever any coefficient, floor, rounding or input rule (unit,
   P2O5/K2O basis, refusal) changes, so the audit block says which rules made a
   plan. `soil-plan/0.2` added the basis rule above, `soil-plan/0.3` the unit rule,
   `soil-plan/0.4` the zero rule: N, P or K printed as 0 means "not tested" and is never a value, even when
   the farmer confirms it ([evidence](../evidence/REAL_CARD_SEARCH.md#a-printed-0-is-not-a-measurement)).
   `soil-plan/0.5` recognises P2O5 and K2O in the forms OCR gives small lowered digits
   ("P_2O{", "P₂Os", "P,O5") and asks when the basis is not settled. Before it, everything that
   was not written "P2O5" or "K2O" counted as the element: 2.3 times too much P in the soil
   and too little fertilizer in the plan.

## Alternatives considered

- **Use the card's printed recommendation directly.** Not instead of the
  engine: cards use state blanket bands, while STCR adjusts to the field's
  actual values and yield target. Shown side by side (point 5).
- **Generic nutrient-balance formula for unsupported crops.** Rejected: no
  source, no way to check units, and it would look as authoritative as the
  STCR profiles.

## Consequences

- Coverage stays narrow (Tamil Nadu rice) until more profiles are transcribed
  and tested. The plan page says which crops and districts are supported.
- Organic-manure terms of the equations are not used; the plan states that it
  assumes no FYM or green manure.

## How we will know it worked

- Every profile in `profiles.py` has a source page and is covered by a
  printed-row test.
- `scripts/check_claims.py` fails on any README claim of crops or states not in
  `profiles.py`.
