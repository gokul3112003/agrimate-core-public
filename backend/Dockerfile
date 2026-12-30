# syntax=docker/dockerfile:1
# Express API (ADR-0005, DEPLOYMENT.md). Three stages: compile TypeScript, install production
# dependencies only, then a small runtime image that holds nothing but dist/, migrations/ and
# node_modules (no TypeScript, no tests, no dev dependencies, no .git, no .env).
#
# Base image: Node 22 LTS (the version CI tests on; Node 20 reached end of life on 2026-04-30).
# Pinned by digest so a build today is the build tomorrow; bump the digest on purpose (monthly,
# or when a CVE lands). Digest looked up on 2026-12-21 through mirror.gcr.io; re-check against
# Docker Hub with `docker buildx imagetools inspect node:22-alpine` before relying on it.
ARG NODE_IMAGE=node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400

# ---- build: all dependencies, compile src/ to dist/ ----
FROM ${NODE_IMAGE} AS build
WORKDIR /app
COPY package.json package-lock.json ./
# --ignore-scripts: no dependency may run code at install time (none of ours needs it).
RUN npm ci --ignore-scripts
COPY tsconfig.json ./
COPY src ./src
RUN npm run build

# ---- prod-deps: production dependencies only ----
FROM ${NODE_IMAGE} AS prod-deps
WORKDIR /app
ENV NODE_ENV=production
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts && npm cache clean --force

# ---- runtime ----
FROM ${NODE_IMAGE} AS runtime
LABEL org.opencontainers.image.title="agrimate-api" \
      org.opencontainers.image.description="AGRIMATE Express API (phone OTP sign-in, marketplace, input requests)" \
      org.opencontainers.image.source="https://github.com/gokul3112003/agrimate-core-public"
# Nothing is installed at run time, so npm, Yarn and Corepack go: on 23 Dec 2026 npm's own dependencies had 1 critical
# and 35 high findings with a fix. Alpine's updates since the base image was built come in. Change the date to fetch
# them again on a machine that has a build cache.
ARG PATCHED_ON=2026-12-23
RUN echo "Alpine updates of $PATCHED_ON" && apk upgrade --no-cache \
    && rm -rf /usr/local/lib/node_modules /opt/yarn-* \
    && rm /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack /usr/local/bin/yarn /usr/local/bin/yarnpkg
ENV NODE_ENV=production
WORKDIR /app
# Root-owned and read-only to the app: the process can neither rewrite its own code nor write
# anywhere in the image, so the image works with a read-only root filesystem (compose `read_only`).
COPY --from=prod-deps /app/node_modules ./node_modules
COPY --from=build /app/dist ./dist
COPY package.json ./
COPY migrations ./migrations
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
# 1000:1000 is the `node` user of the base image. A numeric id lets Kubernetes-style
# `runAsNonRoot` checks verify it without reading /etc/passwd.
USER 1000:1000
# Informational: the port is PORT (default 3000). Cloud Run sets PORT from the service's containerPort.
EXPOSE 3000
# /health answers 200 only when Postgres answers, so this also catches a lost database.
# Cloud Run ignores HEALTHCHECK: configure its startup and liveness probes on GET /health (docs/PRODUCTION_READINESS.md).
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=6 \
    CMD ["sh", "-c", "wget -q -O /dev/null \"http://127.0.0.1:${PORT:-3000}/health\" || exit 1"]
# The entrypoint forwards SIGTERM/SIGINT to node (see the script). Migrations run on start unless
# MIGRATE_ON_START=0; set it to 0 to run `node dist/migrate.js` as a separate step (DEPLOYMENT.md).
ENTRYPOINT ["/bin/sh", "/usr/local/bin/docker-entrypoint.sh"]
CMD ["node", "dist/index.js"]
