"""Minotaur service: the stateless decision API (SRS Appendix D, FR-M-24).

* ``POST /decide``: one decision for one tick of one game. Everything the
  decision needs is in the request, so any pod can answer any decision.
  The request is validated strictly (``mazecore.decision_api``): a missing,
  wrongly typed or unlisted field is a 422, which is how FR-G-04 is
  enforced. A request whose ``config_hash`` differs from this pod's is a 409
  and gets no decision; the game server then falls back to its own copy of
  the same policy.
* ``GET /health``: liveness and readiness (FR-D-04), with the build, the
  model version and the configuration fingerprint. Not logged.

Phase 2 serves the rule-based Minotaur (``mazecore.policy``), the same code
the game server falls back to (FR-M-22). Every decision is logged as a
``minotaur_decision`` event and every request except ``/health`` as an
``http_request`` (SRS Appendix B).

Run from ``minotaur/`` with ``uv run uvicorn app.main:app --reload``.
"""

from __future__ import annotations

import socket
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from mazecore.buildinfo import BuildInfo
from mazecore.confighash import config_hash as load_config_hash
from mazecore.decision_api import DecisionRequest, DecisionResponse
from mazecore.eventlog import EventLog
from mazecore.maze import Level, load_level
from mazecore.policy import MODEL_VERSION, Observation, RuleBasedPolicy
from mazecore.settings import RuleSettings, load_rule_settings
from pydantic import ValidationError

from app import __version__

SERVICE = "minotaur"
UNLOGGED_PATHS = frozenset({"/health"})


def _cell(value: list[int] | None) -> tuple[int, int] | None:
    return None if value is None else (value[0], value[1])


def create_app(
    build: str | None = None,
    *,
    level: Level | None = None,
    rules: RuleSettings | None = None,
    config_hash: str | None = None,
    events: EventLog | None = None,
) -> FastAPI:
    env_info = BuildInfo.from_env()
    info = BuildInfo(
        build=env_info.build if build is None else build,
        commit=env_info.commit,
        model_version=MODEL_VERSION,
    )
    level = load_level() if level is None else level
    rules = load_rule_settings() if rules is None else rules
    config_hash = load_config_hash() if config_hash is None else config_hash
    events = EventLog(SERVICE, info) if events is None else events
    policy = RuleBasedPolicy(level, rules)
    _ = policy.patrol_points  # derive once at startup, not on the first decision
    pod = socket.gethostname()
    safe = level.all_safe_cells

    app = FastAPI(title="Minotaur Maze minotaur service", version=__version__)
    app.state.events = events
    app.state.policy = policy

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        method, path = request.method, request.url.path
        logged = path not in UNLOGGED_PATHS
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            events.error(f"unhandled exception on {method} {path}", exc)
            if logged:
                events.http_request(method, path, 500, (time.perf_counter() - start) * 1000)
            raise
        if logged:
            events.http_request(method, path, response.status_code, (time.perf_counter() - start) * 1000)
        return response

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {
            "status": "ok",
            "service": SERVICE,
            "build": info.build,
            "model_version": info.model_version,
            "config_hash": config_hash,
        }

    @app.post("/decide")
    async def decide(request: Request) -> JSONResponse:
        start = time.perf_counter()
        try:
            req = DecisionRequest.model_validate_json(await request.body())
        except ValidationError as exc:
            errors = exc.errors(include_url=False, include_context=False, include_input=False)
            return JSONResponse({"detail": errors}, status_code=422)
        if req.config_hash != config_hash:
            return JSONResponse(
                {"detail": "config_hash mismatch", "config_hash": config_hash}, status_code=409
            )
        here = _cell(req.minotaur)
        if here is None or not level.maze.is_walkable(here) or here in safe:
            return JSONResponse({"detail": "minotaur must be walkable and outside every safe zone"}, 422)
        for name in ("sighting", "noise"):
            cell = _cell(getattr(req, name))
            if cell is not None and not level.maze.is_walkable(cell):
                return JSONResponse({"detail": f"{name} must be a walkable cell"}, 422)

        decision = policy.decide(
            Observation(
                tick=req.tick,
                minotaur=here,
                idle_ticks=req.idle_ticks,
                sighting=_cell(req.sighting),
                noise=_cell(req.noise),
                memory=req.memory,
            )
        )
        response = DecisionResponse(
            move=None if decision.move is None else decision.move.name.lower(),
            mode=decision.mode,
            predicted_exit=decision.predicted_exit,
            exit_confidence=None,
            intercept_cell=None,
            model_version=decision.model_version,
            memory=decision.memory,
        )
        events.emit(
            "minotaur_decision",
            game_id=req.game_id,
            source=req.source,
            bot_style=req.bot_style,
            mode=response.mode,
            predicted_exit=response.predicted_exit,
            exit_confidence=response.exit_confidence,
            intercept_cell=response.intercept_cell,
            latency_ms=round((time.perf_counter() - start) * 1000, 3),
            pod=pod,
        )
        return JSONResponse(response.model_dump())

    return app


app = create_app()
