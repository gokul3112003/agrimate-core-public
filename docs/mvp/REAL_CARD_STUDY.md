# Real-card reader study protocol

Collect at least 50 permissioned Soil Health Cards before reporting real-card results.
Use synthetic data for CI; the five-card stand-in in `ml/tests/fixtures/real-card-study/`
reuses the five images already in `ml/samples/`. Its fifth card has denied consent.
These fixtures provide no evidence about accuracy on real cards.

**Collection and consent.** A custodian assigns random study IDs, removes personal details
from the study images before hashing, and keeps the identity key and original images in
restricted storage outside git. Obtain permission for evaluation, record withdrawal and
remove withdrawn cards before prediction. No real images, filenames, identities or raw
reference values enter git. Store images outside the dataset directory, named by their
lowercase SHA-256 digest (no extension). Retain only permissioned study metadata and hashes
in version control, subject to the collection agreement.

**Layout.** Use three JSONL files, one object per line:

- `labels.jsonl`: existing generator format (`id`, `image`, `is_soil_test_report`, `fields`),
  with `image` set to the image digest and an additional `sha256`. Each field has `label`,
  `value`, `value_text`, `unit`, `legible` (plus optional generator metadata).
- `consent.jsonl`: `id`, `sha256`, `consent_given` (`yes`/`no`), `collector` pseudonym,
  ISO `date`, `allowed_uses` (list, must include `evaluation`). Missing permission or use
  means skip; the image is never opened. IDs must be opaque study IDs, never filenames.
- `agronomist.jsonl`: `id`, `reviewer` pseudonym, `fields` in the same field format.
  One or two independent reviewers transcribe pH, EC, OC, N, P, K without reader output.
  Missing fields are null; unreadable fields have `legible: false`. Freeze references
  before prediction. The first row per card is the predesignated primary reference;
  a second reviewer measures agreement, without choosing whichever answer fits predictions.

**Blinding and sealing.** The custodian supplies the prediction operator an isolated directory
containing only `consent.jsonl` and access to the consented, hash-named images. Keep labels
and agronomist references under a different account/access boundary. From `ml/`:

```sh
python -m app.cli eval-real /study/blind --images /study/images --sealed /study/predictions.json --seed 42
# Custodian records the printed SHA-256 independently BEFORE unblinding.
python -m app.cli score-real /study/private --sealed /study/predictions.json --seal-sha256 RECORDED_DIGEST > /study/results.json
```

Prediction never opens either reference file, passes only image bytes to the reader,
shuffles with the fixed seed, and writes exclusively to a new owner-readable file.
Do not inspect references, retune thresholds or repeat the study after unblinding.
The read-only file and externally recorded digest detect later replacement; they are
not encryption or a substitute for the account boundary. The private scoring directory
has the same frozen consent manifest and the agronomist file; scoring needs no images.

**Scoring and reporting.** Report cards collected, consented, skipped and scored; reader
version/engine, threshold, seed and seal digest. For each of the six fields and all field
observations combined, report accepted/total (coverage), refused/total, and wrong/accepted
(silent-error rate), each with k, n and Wilson 95% interval. Every scored card contributes
six field opportunities, including absent fields; reading an absent or illegible field is
an error. Reuse the harness's numeric/unit comparison, including nutrient normalization.
Per-field confusion lists include reference/prediction pairs and correct/silent/refused
outcomes for continuous values. With two reviewers, report paired exact agreement with
Wilson interval and n using the same comparison; missing pairs are excluded. Report
unresolved reference disagreements and study limitations alongside results. Overall
intervals describe pooled fields, which can be correlated within cards. Publish only
aggregate results; keep the detailed confusion output restricted. No real-card performance
claim is justified until collection and blinded scoring have actually occurred.
