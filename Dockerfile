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
    UV_LINK_MODE=copy

RUN useradd --create-home --uid 10001 interlock \
    && mkdir -p /app \
    && chown interlock:interlock /app
WORKDIR /app

COPY --chown=interlock:interlock pyproject.toml uv.lock README.md DATA.md LICENSE mock_amber.py ./
COPY --chown=interlock:interlock src/ ./src/
COPY --chown=interlock:interlock examples/ ./examples/
COPY --chown=interlock:interlock eval/ ./eval/
COPY --chown=interlock:interlock scripts/ ./scripts/
COPY --from=ui --chown=interlock:interlock /ui/dist ./ui/dist

USER interlock
RUN uv sync --frozen --no-dev

EXPOSE 8765 8770
ENTRYPOINT ["interlock"]
CMD ["serve", "--http", "--host", "0.0.0.0", "--port", "8765"]
