# Licences of what we ship

Our own code is licensed under Apache-2.0 (see [LICENSE](../LICENSE)). It uses other people's open-source software, and each part keeps its own
licence. This page says what those licences ask of us and which check watches it. It is an engineering record, not legal
advice.

| Part | Licences | What we do |
|---|---|---|
| Code the website sends to a browser (Next.js, React, core-js and others) | MIT, BSD-3-Clause, Apache-2.0 | Their texts must travel with the code. They are in `/licences.txt`, linked at the bottom of every page |
| npm packages on the servers | MIT, ISC, BSD, Apache-2.0, BlueOak-1.0.0 | Nothing to send while they run on our own server |
| Python packages of the card reader | the same kinds; `certifi` and part of `tqdm` MPL-2.0 | We change none of their files |
| Libraries inside those Python packages | mostly BSD and MIT; FFmpeg (in OpenCV) and GEOS (in Shapely) LGPL | They are separate files that can be replaced. `licence_report.py` lists all of them |
| The two text recognition models | Apache-2.0 | Source and checksums in [ml/models/MODELS.md](../ml/models/MODELS.md) |
| Statistics of 345,288 Soil Health Cards ([Zenodo 24269013](https://zenodo.org/records/24269013), Gupta & Sisaudia 2026) | CC BY 4.0 | National quartiles and the share of zeros, unchanged, in `ml/app/synth/cards.py`. Credit is there and in [evidence/REAL_CARD_SEARCH.md](evidence/REAL_CARD_SEARCH.md) |
| Debian and Alpine system packages | many are GPL or LGPL, such as the shell and the C library | They run next to our code and are not part of it |

**If an image is ever given to somebody else** (a customer who runs it himself, a public registry), that is
distribution. Then the texts of all these licences have to come with it, and the GPL and LGPL parts also need an offer
of their source code. The images are not ready for that: the Alpine ones (database, API, website) have no texts of
their system packages, and the website's has none of its server packages. Have a lawyer look before the first such
delivery.

## The checks

- `scripts/licence_report.py`, called by `scripts/scan_images.sh` on the four images: fails on a licence that is not on
  its list, on a package without a readable licence, on an unknown library inside a Python package, and on an exception
  that is no longer needed. It writes the full list to `out/sbom/<image>.licences.txt`.
- `npm run notices -- --check` in `frontend/`: fails when the build sends a package to the browser whose licence text is
  not in `/licences.txt`, or when that file is out of date. After an update, `npm run notices` writes it again.
- `ml/tests/test_models.py`: fails when a model file is not the one whose licence was read.
- `frontend/e2e/surface.cjs`: the running website serves the texts and links to them.

When one of them stops an update: read the new package's licence first, then add it to the list with a reason or take
the package out.
