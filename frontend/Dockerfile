# syntax=docker/dockerfile:1
# Next.js app, standalone build (ADR-0005, DEPLOYMENT.md). The runtime image holds only
# .next/standalone (a traced server.js plus the few node_modules it needs), .next/static and
# public/: no devDependencies, no source, no tests, no .env, no .git.
#
# NEXT_PUBLIC_API_URL and NEXT_PUBLIC_ML_URL are public URLs that Next.js writes into the browser
# bundle and the Content-Security-Policy (src/proxy.ts) at BUILD time. Build one web image per
# environment; changing them at run time does nothing. They are not secrets: never pass a secret
# as a build argument (it would be readable with `docker history`).
#
# Base image: Node 22 LTS (CI's version; Node 20 reached end of life on 2026-04-30), pinned by
# digest. Looked up on 2026-12-21 through mirror.gcr.io; re-check against Docker Hub with
# `docker buildx imagetools inspect node:22-alpine` and bump on purpose.
ARG NODE_IMAGE=node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400

# ---- build ----
FROM ${NODE_IMAGE} AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY package.json package-lock.json ./
# --ignore-scripts: no dependency may run code at install time (none of ours needs it).
RUN npm ci --ignore-scripts
ARG NEXT_PUBLIC_API_URL=http://localhost:3000
ARG NEXT_PUBLIC_ML_URL=http://localhost:8000
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL NEXT_PUBLIC_ML_URL=$NEXT_PUBLIC_ML_URL
COPY . .
RUN npm run build

# ---- runtime ----
FROM ${NODE_IMAGE} AS runtime
LABEL org.opencontainers.image.title="agrimate-web" \
      org.opencontainers.image.description="AGRIMATE Next.js web app (standalone server)" \
      org.opencontainers.image.source="https://github.com/gokul3112003/agrimate-core-public"
# Nothing is installed at run time, so npm, Yarn and Corepack go: on 23 Dec 2026 npm's own dependencies had 1 critical
# and 35 high findings with a fix. Alpine's updates since the base image was built come in. Change the date to fetch
# them again on a machine that has a build cache.
ARG PATCHED_ON=2026-12-23
RUN echo "Alpine updates of $PATCHED_ON" && apk upgrade --no-cache \
    && rm -rf /usr/local/lib/node_modules /opt/yarn-* \
    && rm /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack /usr/local/bin/yarn /usr/local/bin/yarnpkg
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3001 HOSTNAME=0.0.0.0
WORKDIR /app
# Code stays root-owned (the app cannot rewrite itself). Next.js writes only to .next/cache, which
# is the one directory handed to the app; with `read_only: true` mount a tmpfs there (compose file).
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
COPY --from=build /app/public ./public
RUN mkdir -p .next/cache && chown 1000:1000 .next/cache
# 1000:1000 is the `node` user of the base image (numeric so `runAsNonRoot` checks can verify it).
USER 1000:1000
# Informational: the port is PORT (default 3001). Cloud Run sets PORT from the service's containerPort.
EXPOSE 3001
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=6 \
    CMD ["sh", "-c", "wget -q -O /dev/null \"http://127.0.0.1:${PORT:-3001}/\" || exit 1"]
# `node` is PID 1 here and Next.js's server handles SIGTERM itself (graceful close), so no wrapper.
CMD ["node", "server.js"]
