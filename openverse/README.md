# AgriMate | OpenVerse '26 demo

[Open the live planner](https://agrimate-openverse26.varshasrao06.chatgpt.site) or download and open index.html locally. No sign-in, installation or remote model calls. The hosted page needs a connection for its initial load.

## Three decisions to try

1. Clear card. Confirm 230 / 26 / 230. Change DAP stock from 0 to 5 kg. The field amount stays at 53.8 kg. Two bags become one. The total drops from INR 6,499.50 to INR 5,149.50 at the example prices. This is a change in immediate expenditure. Annual savings were not measured.
2. Smudged K. The obscured value is withheld. Check the practice lab reference, type 230 and confirm. Editing a reading requires a fresh review.
3. Unknown P form. The number 47.5 alone is ambiguous. Elemental P falls outside the demonstrated range. Select oxide as printed in the sample lab copy, then confirm for 59.8 kg DAP.

Try the Tamil toggle and download the shopping list. Technical notes are in English.

## Implementation and limits

The browser compares pixels from fixed boxes on synthetic cards to locally drawn digit templates. User photos stay local and require manual transcription. The separate CPU RapidOCR service in this repository is not running on the static website. Real-card accuracy is unverified.

One educational profile is supported. Thanjavur, Adanur soil, kharif CR 1009, 70 q/ha, one acre, no organic inputs. The calculation credits DAP nitrogen before calculating urea. See ml/app/soil and [ICAR-IISS p.36](https://iiss.res.in/old/downloads/stcr%20Crop%20wise%20Recommendations.pdf#page=36). Seek agricultural officer review before field use.

## Reproduce from the repository root

    node openverse/build.cjs
    node openverse/test.cjs
    python3 -B openverse/verify.py

Node 20 and Python 3.11. Twelve purchase and quantity checks plus ten refusal cases passed. All 96 input combinations matched the original Python arithmetic for this one profile. The comparison used lightweight output containers because Pydantic was unavailable. It excludes OCR and field validation.

## Prior work and assistance

AgriMate and its equations predate Round 3. Base commit f07b45ca2572da6ea988ffee9ecc2b8172ba3a01. The openverse directory was implemented through the NexusCode Event IDE with OpenAI Codex assistance for development, testing and documentation. The website uses the unchanged Event IDE build.
