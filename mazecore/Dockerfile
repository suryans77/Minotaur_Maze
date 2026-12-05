# syntax=docker/dockerfile:1
#
# Shared core test image (SRS Appendix A). Build from the REPOSITORY ROOT:
#
#   docker build -f mazecore/Dockerfile --target test .
#
# Only a test stage: mazecore is not deployed on its own. game/, minotaur/ and
# simbots/ copy it into their own images through a path dependency.

ARG PYTHON_IMAGE=python:3.11-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.10

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS deps
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/minotaur/mazecore/.venv
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /opt/minotaur/mazecore
COPY mazecore/pyproject.toml mazecore/uv.lock mazecore/.python-version ./
RUN uv sync --frozen --no-install-project

FROM deps AS test
COPY levels/ /opt/minotaur/levels/
COPY config/ /opt/minotaur/config/
COPY mazecore/ ./
RUN uv sync --frozen \
 && uv run --frozen --no-sync pytest -q -p no:cacheprovider \
 && uv run --frozen --no-sync ruff check --no-cache .
