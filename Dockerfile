# syntax=docker/dockerfile:1

# ---------- Stage 1: build ----------
# Installs the exact locked dependencies and the app into /app/.venv.
FROM python:3.14.7-slim-trixie AS build

# Release version, passed in by CI (e.g. 1.4.0). Local builds keep pyproject's version.
ARG APP_VERSION=""

COPY --from=ghcr.io/astral-sh/uv:0.12.18 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Dependencies first: this layer is reused until uv.lock changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# Then the app itself. The licence file is part of the package (pyproject.toml).
COPY README.md LICENSE ./
COPY src ./src
RUN if [ -n "$APP_VERSION" ]; then uv version "$APP_VERSION" --no-sync; fi \
    && uv sync --locked --no-dev --no-editable

# ---------- Stage 2: runtime ----------
# Only Python, the finished environment and a non-root user.
# No uv, no build tools, no source tree.
FROM python:3.14.7-slim-trixie AS runtime

# Install the operating system's latest security updates, remove pip (not needed
# at runtime, and it bundles its own outdated libraries), then create the
# non-root user the server runs as.
RUN apt-get update \
    && apt-get upgrade --yes --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall --yes --quiet pip \
    && groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home app

# Owned by root and only readable by the app user, so the app cannot modify itself.
COPY --from=build /app/.venv /app/.venv

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TRANSPORT=streamable-http \
    HOST=0.0.0.0 \
    PORT=8000

USER 10001
EXPOSE 8000

CMD ["ebisearch-mcp"]
