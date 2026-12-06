# syntax=docker/dockerfile:1
#
# Sim bots image: the four scripted players and the runner (SRS FR-M-06,
# 6.2 step 6). Build from the REPOSITORY ROOT:
#
#   docker build -f simbots/Dockerfile --target test .
#   docker build -f simbots/Dockerfile -t simbots:42 .
#   docker run --rm --network <app network> simbots:42 --url ws://frontend:8080/ws --require-complete
#
# Used by the pipeline's integration stage and by Docker Compose; never
# deployed to the cluster. The bots only use the game WebSocket.

ARG PYTHON_IMAGE=python:3.11-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.10

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS deps
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/minotaur/simbots/.venv
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /opt/minotaur/simbots
COPY mazecore/pyproject.toml /opt/minotaur/mazecore/pyproject.toml
COPY simbots/pyproject.toml simbots/uv.lock simbots/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project --no-install-package mazecore
COPY mazecore/mazecore /opt/minotaur/mazecore/mazecore
RUN uv sync --frozen --no-dev --no-install-project

FROM deps AS test
RUN uv sync --frozen --no-install-project
COPY levels/ /opt/minotaur/levels/
COPY config/ /opt/minotaur/config/
COPY datasets/exclusions.json /opt/minotaur/datasets/exclusions.json
COPY simbots/ ./
RUN uv run --frozen --no-sync pytest -q -p no:cacheprovider \
 && uv run --frozen --no-sync ruff check --no-cache .

# The dataset generator (simbots.datagen, Build Plan Phase 3; Jenkinsfile.datagen).
# It validates games against the level, so it carries levels/ and config/.
# Mount the checkout's datasets/ at /opt/minotaur/datasets for the manifests
# and the exclusion list, and run it with --user so they stay yours:
#
#   docker build -f simbots/Dockerfile --target datagen -t minotaur-datagen .
#   docker run --rm --network minikube --user "$(id -u):$(id -g)" \
#     -v "$PWD/datasets:/opt/minotaur/datasets" -e ELASTIC_PASSWORD \
#     -e ES_URL=http://host.docker.internal:9200 minotaur-datagen play ...
FROM deps AS datagen
COPY levels/ /opt/minotaur/levels/
COPY config/ /opt/minotaur/config/
COPY datasets/exclusions.json /opt/minotaur/datasets/exclusions.json
COPY simbots/simbots ./simbots
ENV PATH=/opt/minotaur/simbots/.venv/bin:$PATH
ENTRYPOINT ["python", "-m", "simbots.datagen"]

FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/minotaur/simbots/.venv/bin:$PATH
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /opt/minotaur/simbots
COPY --from=deps /opt/minotaur/simbots/.venv ./.venv
COPY --from=deps /opt/minotaur/mazecore /opt/minotaur/mazecore
COPY simbots/simbots ./simbots
USER 10001
ENTRYPOINT ["python", "-m", "simbots.run"]
CMD ["--url", "ws://frontend:8080/ws", "--games-per-style", "1", "--require-complete"]
