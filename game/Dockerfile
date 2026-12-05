# syntax=docker/dockerfile:1
#
# Game server image (SRS FR-D-04, FR-D-24). Build from the REPOSITORY ROOT:
#
#   docker build -f game/Dockerfile --target test .                  # deps + tests + lint
#   docker build -f game/Dockerfile --build-arg BUILD_NUMBER=42 \
#                --build-arg GIT_COMMIT=$(git rev-parse HEAD) -t game:42 .
#
# Stages: deps (locked runtime deps) -> test (dev deps, pytest, ruff) and
# runtime (slim, non-root). The pipeline builds `test` first, so a failing test
# stops the build before any image is pushed (SRS 6.2 step 4).
#
# The image mirrors the repo layout under /opt/minotaur, so mazecore finds
# levels/maze.json and config/game.yaml exactly as it does in a checkout.
# mazecore (SRS Appendix A) is installed editable from /opt/minotaur/mazecore.
# config/game.yaml is copied in, never mounted (FR-D-24).

ARG PYTHON_IMAGE=python:3.11-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.10

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS deps
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/minotaur/game/.venv
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /opt/minotaur/game
COPY mazecore/pyproject.toml /opt/minotaur/mazecore/pyproject.toml
COPY game/pyproject.toml game/uv.lock game/.python-version ./
# Third-party dependencies first, so a change to mazecore does not re-download them.
RUN uv sync --frozen --no-dev --no-install-project --no-install-package mazecore
COPY mazecore/mazecore /opt/minotaur/mazecore/mazecore
RUN uv sync --frozen --no-dev --no-install-project

FROM deps AS test
RUN uv sync --frozen --no-install-project
COPY levels/ /opt/minotaur/levels/
COPY config/ /opt/minotaur/config/
COPY k8s/game.yaml /opt/minotaur/k8s/game.yaml
COPY game/ ./
RUN uv run --frozen --no-sync pytest -q -p no:cacheprovider \
 && uv run --frozen --no-sync ruff check --no-cache .

FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/minotaur/game/.venv/bin:$PATH
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /opt/minotaur/game
COPY --from=deps /opt/minotaur/game/.venv ./.venv
COPY --from=deps /opt/minotaur/mazecore /opt/minotaur/mazecore
COPY levels/ /opt/minotaur/levels/
COPY config/ /opt/minotaur/config/
COPY game/app ./app
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
# Build identity last, so a new build number only invalidates this layer.
ARG BUILD_NUMBER=dev
ARG GIT_COMMIT=unknown
ENV BUILD_NUMBER=${BUILD_NUMBER} \
    GIT_COMMIT=${GIT_COMMIT}
# app.serve: uvicorn without its plain-text access log (the structured
# http_request events replace it), ending games in progress as abandoned on
# SIGTERM (SRS Appendix E, "Shutdown").
CMD ["python", "-m", "app.serve"]
