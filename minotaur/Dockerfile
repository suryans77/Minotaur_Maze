# syntax=docker/dockerfile:1
#
# Minotaur service image (SRS FR-D-04). Phase 1: an empty shell with /health.
# Build from the REPOSITORY ROOT:
#
#   docker build -f minotaur/Dockerfile --target test .
#   docker build -f minotaur/Dockerfile --build-arg BUILD_NUMBER=42 -t minotaur:42 .
#
# Same stage layout as game/Dockerfile: deps -> test, deps -> runtime.

ARG PYTHON_IMAGE=python:3.11-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.10

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS deps
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/minotaur/minotaur/.venv
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /opt/minotaur/minotaur
COPY minotaur/pyproject.toml minotaur/uv.lock minotaur/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project

FROM deps AS test
RUN uv sync --frozen --no-install-project
COPY minotaur/ ./
RUN uv run --frozen --no-sync pytest -q -p no:cacheprovider \
 && uv run --frozen --no-sync ruff check --no-cache .

FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/minotaur/minotaur/.venv/bin:$PATH
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /opt/minotaur/minotaur
COPY --from=deps /opt/minotaur/minotaur/.venv ./.venv
COPY minotaur/app ./app
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
ARG BUILD_NUMBER=dev
ARG GIT_COMMIT=unknown
ENV BUILD_NUMBER=${BUILD_NUMBER} \
    GIT_COMMIT=${GIT_COMMIT}
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
