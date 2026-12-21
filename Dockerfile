FROM node:22-bookworm-slim AS node-deps

WORKDIR /build
COPY package.json package-lock.json* ./
RUN npm install --omit=dev --no-audit --no-fund

FROM python:3.12-slim-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
    ffmpeg \
    fonts-dejavu-core \
    ca-certificates \
 && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
COPY --from=node:22-bookworm-slim /usr/local/bin/node /usr/local/bin/node

RUN useradd --create-home --uid 1000 logotron

WORKDIR /app
COPY pyproject.toml uv.lock* ./
RUN uv sync --no-dev --no-install-project --frozen 2>/dev/null || uv sync --no-dev --no-install-project

COPY --from=node-deps /build/node_modules /app/node_modules
COPY LICENSE README.md package.json ./
COPY examples ./examples
COPY logotron ./logotron
RUN uv sync --no-dev --no-editable --frozen 2>/dev/null || uv sync --no-dev --no-editable

RUN mkdir -p /app/data && chown -R logotron:logotron /app
USER logotron

ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    LOGOTRON_DATA_BASE_DIR=/app/data

ENTRYPOINT ["logotron"]
CMD ["run"]
