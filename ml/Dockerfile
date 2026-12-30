# Soil-card reader + plan API + `agrimate` CLI (ADR-0005). CPU only; no network needed at run time.
# Pinned by digest like the Node images (looked up 2026-12-22 through mirror.gcr.io); bump on purpose.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# `agrimate synth` draws synthetic cards with a fixed set of five fonts (app/synth/cards.py
# CARD_FONTS) so a seed draws the same card here as in CI.
# The upgrade brings in Debian's updates since the base image was built.
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends fonts-dejavu-core fonts-liberation fonts-freefont-ttf \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app ./app
COPY vendor ./vendor
COPY samples ./samples
COPY main.py .
# `agrimate ...` works inside the container like on a laptop.
RUN printf '#!/bin/sh\nexec python -m app.cli "$@"\n' > /usr/local/bin/agrimate && chmod +x /usr/local/bin/agrimate \
    && useradd --create-home --uid 10001 agrimate
# Last of the root steps: takes out apt, pip, Perl and the login tools.
COPY slim_runtime.sh /tmp/
RUN sh /tmp/slim_runtime.sh && rm /tmp/slim_runtime.sh
USER agrimate

# ONNX Runtime would otherwise send usage telemetry to Microsoft (see app/reader/engines.py).
ENV AGRIMATE_READER=offline ORT_DISABLE_TELEMETRY=1
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"
# The service writes its own request line (no client address), so uvicorn's access log is off.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--timeout-graceful-shutdown", "8"]
