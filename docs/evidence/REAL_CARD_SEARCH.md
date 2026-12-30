# Looking for real Soil Health Cards in public sources, 24 Dec 2026

**Result: 0 of the 50 cards that [ADR-0003](../adr/0003-reader-evaluation-protocol.md) asks for, and 1 real filled government
card that may be looked at.** The 50 still have to come from farmers who agree.

## What was searched

About 90 documents: open-access papers (Europe PMC, PLOS, MDPI, Zenodo), government and university pages (Soil Health
Card portal, NITI Aayog, state agriculture departments, KVKs), open image sets (Hugging Face, Roboflow Universe,
Wikimedia Commons, Openverse), and theses.

| Source | Found | Can it count? |
|---|---|---|
| Figure 1 of [PMC9263815](https://pmc.ncbi.nlm.nih.gov/articles/PMC9263815/), CC BY 4.0 | one filled government card, name and phone covered by the authors | **No.** Its card number, survey number and position are readable, and the paper records no consent of the farmer for this use. Used for one private look, below |
| Portal, NITI Aayog and state documents | blank forms and sample cards with invented or partly filled values | No: not a farmer's card. Good for the layout |
| Open image sets | no set of soil cards with a licence | No |
| Theses on Krishikosh | not used: the terms do not allow it | No |
| Scribd, Slideshare and similar | not used: closed to copying | No |
| [Zenodo 24269013](https://zenodo.org/records/24269013), CC BY 4.0 | statistics of 345,288 card records by state and district | Not photos, but the real distribution of the values |

No real card, no crop of one, and no name, phone number, survey number, card number or position is in this repository.

## What one real card showed

`offline-reader/0.2` said "not a soil report" and read nothing. The synthetic cards had a layout of our own, and the
government's differs in ways that mattered:

- the page holds two halves side by side, results and farmer, with rows at different heights;
- column headings run over two or three lines, and OCR joins them ("Sr.No.Parameter");
- a "Normal Level" column repeats numbers and units beside every value;
- the value stands against the vertical line of the next cell, which the smudge check took for ink beside the value;
- fertiliser rows under the table hold N, P or K in their names and kg/ha in their numbers.

| Card | `offline-reader/0.2` | `offline-reader/0.3` |
|---|---|---|
| The real card, as printed in the paper (676 pixels wide) | nothing read | 6 of 6 values read, all correct |
| The same, enlarged 3 times | nothing read | 5 of 6 read, all correct, 1 asked |

**This is not an accuracy figure.** It is one card, and the reader was changed while looking at it. It shows that the
layout can be read, nothing more.

## The redrawn card

`agrimate synth --layout national` draws that layout from the description above, with invented farmers' fields covered
and values that follow the published quartiles. It is a regression test like the other drawn cards, never evidence about
real ones (ADR-0003). The numbers are in [PRODUCTION_READINESS.md](../PRODUCTION_READINESS.md).

## A printed 0 is not a measurement

In the 345,288 records nitrogen is exactly 0 in 12.28%, about 42,400 cards. In 113 of 710 districts it is at least half
of them: 77% in Punjab, 92.5% in Haryana, 92.6% in Rajasthan, 0.21% in Tamil Nadu. The authors say that these samples
were most likely not analysed for nitrogen.

AGRIMATE took such a 0 as a value once the farmer confirmed it. For the Tamil Nadu rice profile that gave 263.4 kg of
nitrogen per hectare, against 159.4 for a soil with 200 kg/ha. Since `soil-plan/0.4`, N, P or K printed as 0 counts as
"not tested", also when it is confirmed, and the app asks for a new test instead of a plan.

The scorer had the same blind spot: it called a printed 0 that was read as 0 a wrong reading. With 1 card in 8, that would
have spoiled the count on real cards.

## Real Tamil Nadu soils lie below the range of most dose profiles

The middle half of the Tamil Nadu records has 132 to 181 kg/ha of nitrogen, and the median is 152. Most of our dose
profiles were measured on soils from 180 kg/ha up. So about three in four real Tamil Nadu cards would get a plan with the
"outside the tested range" warning. That is one more question for the agronomist who signs off the profiles.

## Source and licence

Gupta & Sisaudia (2026), *India-SHC-quality-assessment* v1.0.0, <https://doi.org/10.5281/zenodo.24269013>, CC BY 4.0.
We use its national quartiles and its share of zeros, unchanged, in `ml/app/synth/cards.py`.
