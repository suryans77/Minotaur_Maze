"""Minotaur service: Phase 1 empty shell.

It exists so the pipeline can build, push and deploy it alongside ``game``
from the start (Build Plan, Phase 1). It makes no decisions yet: the
decision API, A* hunting, the rule-based fallback and the
``minotaur_decision`` event arrive in Phase 2.

* ``GET /health``: liveness and readiness check (FR-D-04). Also reports the
  build number baked into the image, so a deploy can be checked from inside
  the cluster.

Run from ``minotaur/`` with ``uv run uvicorn app.main:app --reload``.
"""

from __future__ import annotations

import os

from fastapi import FastAPI

from app import __version__

SERVICE = "minotaur"


def create_app(build: str | None = None) -> FastAPI:
    build = (os.environ.get("BUILD_NUMBER", "").strip() or "dev") if build is None else build
    app = FastAPI(title="Minotaur Maze minotaur service", version=__version__)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE, "build": build}

    return app


app = create_app()
