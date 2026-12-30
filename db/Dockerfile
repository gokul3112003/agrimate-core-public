# Postgres 16 for both compose files: the official image, minus what we do not need, plus today's Alpine updates.
#
# Why not the official image as it is: it is rebuilt rarely. On 23 Dec 2026 it carried 48 critical and high findings
# with a fix (scripts/scan_images.sh). 38 of them are in gosu, a Go program whose only job is to drop from root to the
# postgres user at start. This image starts as postgres, so gosu goes. A new volume gets the right owner from the
# image; a volume made by the official image has the same owner (uid 70), so it can be used as it is.
FROM postgres:16-alpine@sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93
# Alpine updates within the same release. Change the date to fetch them again on a machine that has a build cache.
ARG PATCHED_ON=2026-12-23
RUN echo "Alpine updates of $PATCHED_ON" && apk upgrade --no-cache && rm /usr/local/bin/gosu
USER 70:70
