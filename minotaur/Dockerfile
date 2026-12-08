# syntax=docker/dockerfile:1
#
# Minotaur service image (SRS FR-D-04, FR-M-24). Build from the REPOSITORY ROOT:
#
#   docker build -f minotaur/Dockerfile --target test .
#   docker build -f minotaur/Dockerfile --build-arg BUILD_NUMBER=42 -t minotaur:42 .
#
# Same stage layout as game/Dockerfile: deps -> test, deps -> runtime. Like
# the game image it bakes in levels/ and config/game.yaml (FR-D-24), so a
# build's two services agree on the maze and its settings; the config_hash
# check (SRS Appendix D) catches a pairing of builds that do not.
#
# Phase 4: the service imports the shared feature package (features/, FR-M-23)
# and LightGBM, which needs the OpenMP runtime (libgomp1). A trained exit
# predictor is baked in from minotaur/model/ (model.txt + metadata.json) to
# /opt/minotaur/model, the MODEL_DIR the service reads at startup:
#
#   * the model pipeline (Jenkinsfile.model) puts a model that passed every
#     gate there and tags the image minotaur:model-<build> (FR-M-13);
#   * the app pipeline (Jenkinsfile) puts the model the cluster is serving
#     there, so an app build carries the production model forward;
#   * empty (only its README), the image serves the rule-based Minotaur, as
#     in Phase 2. A model that is present but does not load stops the pod
#     from becoming ready (FR-D-17).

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
RUN apt-get update  && apt-get install -y --no-install-recommends libgomp1  && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/minotaur/minotaur
COPY mazecore/pyproject.toml /opt/minotaur/mazecore/pyproject.toml
COPY features/pyproject.toml /opt/minotaur/features/pyproject.toml
COPY minotaur/pyproject.toml minotaur/uv.lock minotaur/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project       --no-install-package mazecore --no-install-package minotaur-features
COPY mazecore/mazecore /opt/minotaur/mazecore/mazecore
COPY features/features /opt/minotaur/features/features
RUN uv sync --frozen --no-dev --no-install-project

FROM deps AS test
RUN uv sync --frozen --no-install-project
COPY levels/ /opt/minotaur/levels/
COPY config/ /opt/minotaur/config/
COPY minotaur/ ./
# The tests write their own tiny models; a model baked in from minotaur/model/
# must not change what they serve.
ENV MODEL_DIR=
RUN uv run --frozen --no-sync pytest -q -p no:cacheprovider \
 && uv run --frozen --no-sync ruff check --no-cache .

FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/minotaur/minotaur/.venv/bin:$PATH
RUN apt-get update  && apt-get install -y --no-install-recommends libgomp1  && rm -rf /var/lib/apt/lists/*  && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /opt/minotaur/minotaur
COPY --from=deps /opt/minotaur/minotaur/.venv ./.venv
COPY --from=deps /opt/minotaur/mazecore /opt/minotaur/mazecore
COPY --from=deps /opt/minotaur/features /opt/minotaur/features
COPY levels/ /opt/minotaur/levels/
COPY config/ /opt/minotaur/config/
COPY minotaur/app ./app
# Last, so a new model rebuilds only this layer. Read-only, like the rest.
COPY minotaur/model/ /opt/minotaur/model/
ENV MODEL_DIR=/opt/minotaur/model
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
ARG BUILD_NUMBER=dev
ARG GIT_COMMIT=unknown
ENV BUILD_NUMBER=${BUILD_NUMBER} \
    GIT_COMMIT=${GIT_COMMIT}
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
