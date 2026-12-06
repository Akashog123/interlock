# The review UI is built once, here, so the image needs no Node at run time.
FROM node:24-slim AS ui
WORKDIR /ui
COPY ui/package.json ui/package-lock.json ./
RUN npm ci
COPY ui/ ./
RUN npm run build

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.26 /uv /usr/local/bin/uv

ENV PATH="/app/.venv/bin:$PATH" \
    INTERLOCK_IN_CONTAINER=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    TESSDATA_PREFIX=/usr/share/tesseract-ocr/5/tessdata

# English OCR data for scanned pages; PyMuPDF has the OCR engine built in.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 10001 interlock \
    && mkdir -p /app/logs /app/.cache \
    && chown interlock:interlock /app \
    && chmod 1777 /app/logs /app/.cache
WORKDIR /app

# Picks the user (the owner of the mounted data/ on Linux, else 10001) and drops to it; see the script.
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN sed -i 's/\r$//' /usr/local/bin/docker-entrypoint.sh && chmod 755 /usr/local/bin/docker-entrypoint.sh

COPY --chown=interlock:interlock pyproject.toml uv.lock README.md DATA.md LICENSE mock_amber.py ./
COPY --chown=interlock:interlock src/ ./src/
COPY --chown=interlock:interlock examples/ ./examples/
COPY --chown=interlock:interlock eval/ ./eval/
COPY --chown=interlock:interlock scripts/ ./scripts/
COPY --from=ui --chown=interlock:interlock /ui/dist ./ui/dist

USER interlock
RUN uv sync --frozen --no-dev

# The entrypoint starts as root only to choose the user and fix an empty mount folder Docker created,
# then runs the app as that non-root user.
USER root
EXPOSE 8765 8770
ENTRYPOINT ["docker-entrypoint.sh", "interlock"]
CMD ["serve", "--http", "--host", "0.0.0.0", "--port", "8765"]
