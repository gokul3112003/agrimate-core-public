# Sample cards (synthetic)

These images are made by `ml/app/synth` (`make_card(seed)`), not photographed. No farmer data.
They let the offline demo run on a stage with no camera (ADR-0005 §6). `labels.json` holds what
each card prints.

| File | Seed | What it tests |
|---|---|---|
| synthetic-card-1.jpg | 3000000 | an ordinary card |
| synthetic-card-2.jpg | 3000001 | potassium printed in ppm |
| synthetic-card-3-p2o5.jpg | 3000002 | phosphorus printed as P2O5 on a long label (QA defect #6) |
| synthetic-card-4-stain.jpg | 3000074 | a stain over the potassium value: the reader must ask for K, not guess |
| synthetic-card-5-ppm-stain.jpg | 3100300 | a stain over a phosphorus value printed in ppm: the question must carry the card's unit |
| synthetic-card-6-lowered.jpg | 2030019, layout `lowered` | P₂O₅ with small lowered digits that OCR gets wrong: the question must leave "P or P₂O₅" open |
| synthetic-not-a-report.jpg | 3000061 | a fee receipt: the reader must refuse it |

    agrimate plan samples/synthetic-card-1.jpg --area 2 --unit acre

Real Soil Health Cards never go into git (DPDP Act 2023).
