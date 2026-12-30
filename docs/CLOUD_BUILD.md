# Checks on Google Cloud Build

`cloudbuild.yaml` runs every check on Google Cloud Build for each push. It exists because GitHub Actions
does not start jobs on this account (billing), so until now the only evidence was a run on a developer
machine. The result shows next to the commit and in the pull request's checks.

| Step | What it does | Fails when |
|---|---|---|
| `api` | backend tests with coverage, the tests on a real Postgres 16, the backup and restore drill, npm audit | a test or the drill fails, or a production dependency has a high or critical advisory |
| `web` | unit tests, type check, lint with no warnings, production build, npm audit | any of them fails |
| `reader` | claims check, vendored files, captions, `scripts/tests`, reader and dose tests with coverage, 100 synthetic cards of each layout through the reader, Python audit | any of them fails, a test is skipped, a reader gate passes 1.5%, or fewer than 85% of the N, P and K values are read |
| `stack` | builds the four images and starts `docker-compose.yml`: health, the card reader with no network, the browser test, axe-core on every page, the recorded demo. Then it starts `docker-compose.prod.yml` with fresh secrets and an empty database, runs the browser test again, holds the scripts back to see what a form does on a slow connection, attacks everything with ZAP and scans the four images it ships | an image does not build, a service is not healthy in 300 s, a browser step fails, ZAP finds something that `scripts/dast/accepted.json` does not explain or causes a server error, or an image has a critical or high finding with a fix |

New are the start of `docker-compose.prod.yml`, the slow connection, ZAP and the image scan. The rest is `.github/workflows/ci.yml`:
`scripts/tests/test_cloudbuild.py` fails when a command there is missing here. One test may be skipped,
the one that needs the font files of the machine that drew the published card set.

The build pushes no image, deploys nothing and reads no secret. The images are deleted with the build
machine. The production start uses the labelled demo sign-in, so it does not test real SMS or TLS.

## The image scan

`bash scripts/scan_images.sh` lists the contents of the images of `docker-compose.prod.yml` (SBOM in `out/sbom/`) and
checks their licences, and compares them with today's vulnerability data. So a build can turn red without a change of ours: a new hole became known.

| What the line says | What to do |
|---|---|
| `FIX NOW` in an Alpine (`db`, `api`, `web`) or Debian (`ml`) package | build again, on your own machine with `--no-cache` |
| `FIX NOW` in an npm or Python package | update it in the lock file or in `ml/requirements.txt` |
| `no fix yet` | nothing to do today. It is listed so that it is not forgotten |
| `accepted` | an exception with its reason, in `scripts/scan_report.py`. It ends with the next version of that package |
| `NOT ALLOWED` | a licence we may not ship, or one nobody has read yet: [LICENCES.md](LICENCES.md) |

## The attack scan

`scripts/dast/run.sh` attacks the running app with ZAP: a crawl of the website, also in a real Firefox, then ZAP's
standard attacks (SQL and command injection, cross-site scripting, path traversal and others) on the website, the card
reader and the API. On the API it is signed in as a demo farmer. The rate limits stay on, so the scan names thousands of
callers in `X-Forwarded-For`, which the API believes only behind a proxy (`TRUST_PROXY`).

`scripts/dast/api.yaml` lists every route of the API with a request that works. `scripts/tests/test_dast.py` fails when a
route is missing there. Four routes are left out because they would end the scan's own session or erase its account.

| What the line says | What to do |
|---|---|
| `FIX` | a finding: fix it with a test. Only if it is wrong, add it to `accepted.json` for that one rule, address and field, with the reason |
| `REMOVE from accepted.json` | the finding is gone, so the exception goes too |
| `Server error [100000]` | the app answered odd input with an error 500. The line shows the request; the log of that service says why |
| `the attack ran out of its 60 minutes` | the machine is too slow for the limit in `plan.yaml`. What was found counts, what was not found does not |
| `the API saved what the signed-in scan sent` failed | the scan was not signed in, or met the rate limit. Its clean result means nothing |

One of ZAP's rules is off: "HTTP Only Site" (10106) asks the same port for HTTPS. The scan attacks the app behind the
place where the TLS proxy goes ([DEPLOYMENT.md](../DEPLOYMENT.md)), so there the answer is always no. Whether ZAP reports
it depends on the machine: with one address for `localhost` it gets a garbled answer and stays silent, with a second one
it tries that too, is refused, and reports a site without HTTPS. The first build on Google stopped on this alert on
24 Dec while the same scan was green here; with a second address for `localhost` it fails here too. What makes plain HTTP safe there is checked instead: `scripts/tests/test_dast.py`
fails when a port of `docker-compose.prod.yml` listens on anything but 127.0.0.1.

What it does not do: it does not test the TLS proxy, it does not look for one farmer reading another's data (`backend/tests/pg/attack.test.ts` does that
for listings and orders), it uploads no photos worth attacking, and it does not replace a penetration test by a person.

## Set it up once (project owner)

Region and project must match everywhere. `P` is the project id. Steps 1 and 2 are shared with
edge-sentinel and pulseai-core: do them once.

```bash
P=<project-id>; R=asia-south1; O=gokul3112003
gcloud services enable cloudbuild.googleapis.com secretmanager.googleapis.com --project=$P

# 1. Connect GitHub. The command prints a link: open it, authorise, install the app on these repositories only.
gcloud builds connections create github github --project=$P --region=$R
gcloud builds connections describe github --project=$P --region=$R   # repeat until COMPLETE

# 2. An identity for the checks that can write logs and nothing else.
gcloud iam service-accounts create ci-checks --project=$P --display-name="CI checks: logs only"
gcloud projects add-iam-policy-binding $P --condition=None --role=roles/logging.logWriter \
  --member=serviceAccount:ci-checks@$P.iam.gserviceaccount.com

# 3. Link this repository and build every push.
gcloud builds repositories create agrimate-core --project=$P --region=$R --connection=github \
  --remote-uri=https://github.com/$O/agrimate-core-public.git
gcloud builds triggers create github --name=agrimate-core-checks --project=$P --region=$R \
  --repository=projects/$P/locations/$R/connections/github/repositories/agrimate-core \
  --branch-pattern='.*' --build-config=cloudbuild.yaml --include-logs-with-status \
  --service-account=projects/$P/serviceAccounts/ci-checks@$P.iam.gserviceaccount.com
```

The code of a pushed branch runs with the `ci-checks` identity, so that account must never get more roles.

## Run a part on your own machine

`bash scripts/cloudbuild_stack.sh` works on any machine with Docker and free ports 3000, 3001 and 8000.
It removes what it started. The other steps install packages as root, so run them in their container:

```bash
docker run --rm -v "$PWD:/workspace:ro" -w /workspace --entrypoint bash \
  "$(sed -n 's/^FROM //p' ml/Dockerfile)" scripts/cloudbuild_checks.sh reader
```

## Cost

Google's price page on 22 December 2026: 2,500 build minutes a month free per billing account on the
default machine (`e2-standard-2`), then USD 0.006 a minute. Google calls the free amount promotional.
`timeout: 7200s` caps one build at two hours. <https://cloud.google.com/build/pricing>

On a machine cut down to 2 cores and 8 GB one build took 19 minutes, before the attack scan was added. That took
7 minutes alone on 4 cores. On Google's 2 cores, next to the other steps, it did not finish in 25 minutes on 24 Dec, so
its limit is 60 now. Since 25 Dec the reader step also plants 1,000 faults in the dose calculation (3 minutes) and reads a
third set of cards; the whole build took 27 minutes on 4 cores, all steps at once. Reckon with an hour or more for a whole build until one has finished: about 35 free builds a month,
shared with the other repositories. Four fifths of the attack time is one rule that tries scripts in a real Firefox.

## Status

Tested on a local Docker daemon with the same mounts, step images and order that Google's
`cloud-build-local` uses. The first build on Google Cloud, 24 Dec, stopped at the attack scan (see above and defect 29
in [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md)); none has passed there yet.
