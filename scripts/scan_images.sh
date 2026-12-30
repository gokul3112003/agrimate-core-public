#!/usr/bin/env bash
# List what is inside each image we ship (SBOM), check its licences and check it for known vulnerabilities.
#
#   bash scripts/scan_images.sh                    the images of docker-compose.prod.yml, already built
#   bash scripts/scan_images.sh <image> [...]      other images
#
# Writes out/sbom/<image>.cdx.json (CycloneDX), .licences.txt and .grype.json. Fails when a critical or high
# finding has a fix (rule: scripts/scan_report.py) or a licence is not one we may ship (rule:
# scripts/licence_report.py). Needs Docker and the network.
#
# Scanners are a supply-chain target themselves, so neither gets the Docker socket, which is root on
# the host. syft reads a copy of the image with no network. grype has the network, for its
# vulnerability data, and sees only syft's list. Both are pinned by digest.
#
# SCAN_DOCKER_ARGS: extra `docker create` arguments for grype, for example a proxy and its CA file.
set -euo pipefail
cd "$(dirname "$0")/.."
SYFT=anchore/syft:v1.58.0@sha256:1be4f32a53fdf0e20751603b88a26853044648089a017cc5cad7f5778a9fda03
GRYPE=anchore/grype:v0.124.0@sha256:4a04a5aa499cf7b31034a7a64adc098d642ab35b76535db878503dfacf8e9a77
[ $# -gt 0 ] || set -- agrimate-prod-db agrimate-prod-api agrimate-prod-web agrimate-prod-ml
out=out/sbom; mkdir -p "$out"
work="$(mktemp -d)"; cid=""
# shellcheck disable=SC2329  # called by the trap
finish() { [ -z "$cid" ] || docker rm -f "$cid" >/dev/null 2>&1 || true; rm -rf "$work"; }
trap finish EXIT

failed=0
for image in "$@"; do
  name="$(basename "${image%%[:@]*}")"
  docker save "$image" -o "$work/image.tar"
  cid="$(docker create --network none -e SYFT_CHECK_FOR_APP_UPDATE=false "$SYFT" scan docker-archive:/image.tar -q \
    --source-name "$name" -o syft-json=/tmp/sbom.json -o cyclonedx-json=/tmp/sbom.cdx.json)"
  docker cp "$work/image.tar" "$cid:/image.tar"
  docker start -a "$cid"
  docker cp "$cid:/tmp/sbom.json" "$work/sbom.json"
  docker cp "$cid:/tmp/sbom.cdx.json" "$out/$name.cdx.json"
  docker rm -f "$cid" >/dev/null; cid=""; rm -f "$work/image.tar"
  packages="$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["artifacts"]))' "$work/sbom.json")"
  [ "$packages" -gt 0 ] || { echo "FAIL  $image: no packages found, so nothing was checked"; failed=1; continue; }
  python3 scripts/licence_report.py "$name" "$work/sbom.json" "$out/$name.licences.txt" || failed=1

  # shellcheck disable=SC2086  # SCAN_DOCKER_ARGS is a list of arguments
  cid="$(docker create ${SCAN_DOCKER_ARGS:-} -v agrimate-grype-db:/db -e GRYPE_DB_CACHE_DIR=/db \
    -e GRYPE_CHECK_FOR_APP_UPDATE=false "$GRYPE" sbom:/tmp/sbom.json -q -o json --file /tmp/report.json)"
  docker cp "$work/sbom.json" "$cid:/tmp/sbom.json"
  docker start -a "$cid"
  docker cp "$cid:/tmp/report.json" "$out/$name.grype.json"
  docker rm -f "$cid" >/dev/null; cid=""
  python3 scripts/scan_report.py "$image: $packages packages" "$out/$name.grype.json" || failed=1
done
exit "$failed"
