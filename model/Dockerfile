# syntax=docker/dockerfile:1
#
# Trainer image (SRS 4.3, 6.3): fetch, train, gates, ablation, sweep, events.
# Build from the REPOSITORY ROOT:
#
#   docker build -f model/Dockerfile --target test .              # tests + lint
#   docker build -f model/Dockerfile -t minotaur-trainer:42 .      # the tool
#   docker run --rm minotaur-trainer:42 --help
#
# The trainer plays its simulated games (fun gate, ablation, sweep, FR-D-23
# fun check) with the game server's own session engine and rules (game/app)
# and the sim bots' own policies (simbots/simbots), so both are copied in at
# their repository paths; trainer/paths.py puts them on sys.path. The image
# mirrors the repository under /opt/minotaur, like the service images.
#
# Dataset manifests (datasets/runs/) are not in the image (.dockerignore):
# Jenkinsfile.model mounts the checked-out ones read-only. The Elasticsearch
# password is passed at run time from the Jenkins credential, never baked in.

ARG PYTHON_IMAGE=python:3.11-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.10

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS deps
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/minotaur/model/.venv
COPY --from=uv /uv /usr/local/bin/uv
# LightGBM needs the OpenMP runtime.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/minotaur/model
COPY mazecore/pyproject.toml /opt/minotaur/mazecore/pyproject.toml
COPY features/pyproject.toml /opt/minotaur/features/pyproject.toml
COPY model/pyproject.toml model/uv.lock model/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project \
      --no-install-package mazecore --no-install-package minotaur-features
COPY mazecore/mazecore /opt/minotaur/mazecore/mazecore
COPY features/features /opt/minotaur/features/features
RUN uv sync --frozen --no-dev --no-install-project
COPY levels/ /opt/minotaur/levels/
COPY config/ /opt/minotaur/config/
COPY datasets/exclusions.json /opt/minotaur/datasets/exclusions.json
COPY game/app /opt/minotaur/game/app
COPY simbots/simbots /opt/minotaur/simbots/simbots

FROM deps AS test
RUN uv sync --frozen --no-install-project
COPY features/ /opt/minotaur/features/
COPY model/ ./
RUN uv run --frozen --no-sync pytest -q -p no:cacheprovider \
 && uv run --frozen --no-sync ruff check --no-cache . \
 && cd /opt/minotaur/features \
 && uv run --frozen --no-sync --project /opt/minotaur/model pytest -q -p no:cacheprovider test \
 && uv run --frozen --no-sync --project /opt/minotaur/model ruff check --no-cache .

FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/minotaur/model/.venv/bin:$PATH
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
COPY --from=deps /opt/minotaur /opt/minotaur
WORKDIR /opt/minotaur/model
COPY model/trainer ./trainer
COPY model/config.yaml ./config.yaml
USER 10001
ENTRYPOINT ["python", "-m", "trainer"]
