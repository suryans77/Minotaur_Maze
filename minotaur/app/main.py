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

**Which Minotaur (Phase 4).** If ``MODEL_DIR`` holds a trained exit
predictor (``model.txt`` and ``metadata.json``, baked into a
``minotaur:model-<build>`` image by the model pipeline), the service runs the
ML Minotaur (``mazecore.intercept``): the rule-based chase and patrol, and
interception towards the predicted exit when the player is out of sight. Its
features come from the shared ``features`` package (FR-M-23), and every
response carries the model's version, ``model-<build>`` (FR-M-05). Without a
model it serves the rule-based Minotaur (``mazecore.policy``), the same code
the game server falls back to (FR-M-22), as in Phase 2.

A model that is present but cannot be loaded (wrong feature schema, corrupt
file) stops the service at startup instead of silently serving another
Minotaur under the model's tag: the pod never becomes ready, the rollout
stalls, and the previous pods keep serving (FR-D-17). If the model fails on
one decision, that decision is made by the rule-based policy, logged with
``model_version: rule-based``, and an ``error`` event is written.

Every decision is logged as a ``minotaur_decision`` event and every request
except ``/health`` as an ``http_request`` (SRS Appendix B).

Run from ``minotaur/`` with ``uv run uvicorn app.main:app --reload``
(``MODEL_DIR=<dir>`` to serve a model).
"""

from __future__ import annotations

import os
import socket
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from features.predictor import LightGBMExitPredictor, has_model
from mazecore.buildinfo import BuildInfo
from mazecore.confighash import config_hash as load_config_hash
from mazecore.decision_api import DecisionRequest, DecisionResponse
from mazecore.eventlog import EventLog
from mazecore.intercept import ExitPredictor, InterceptPolicy
from mazecore.maze import Level, load_level
from mazecore.policy import MODEL_VERSION, Decision, Observation, RuleBasedPolicy
from mazecore.settings import RuleSettings, load_rule_settings
from pydantic import ValidationError

from app import __version__

SERVICE = "minotaur"
UNLOGGED_PATHS = frozenset({"/health"})


def _cell(value: list[int] | None) -> tuple[int, int] | None:
    return None if value is None else (value[0], value[1])


def model_dir_from_env() -> Path | None:
    """``MODEL_DIR``: where a baked-in model lives; unset means no model."""
    raw = os.environ.get("MODEL_DIR", "").strip()
    return Path(raw) if raw else None


def create_app(
    build: str | None = None,
    *,
    level: Level | None = None,
    rules: RuleSettings | None = None,
    config_hash: str | None = None,
    events: EventLog | None = None,
    model_dir: Path | None = None,
    predictor: ExitPredictor | None = None,
) -> FastAPI:
    level = load_level() if level is None else level
    rules = load_rule_settings() if rules is None else rules
    if predictor is None:
        model_dir = model_dir_from_env() if model_dir is None else model_dir
        if model_dir is not None and has_model(model_dir):
            predictor = LightGBMExitPredictor.load(model_dir, level, rules)  # raises: never serve a bad model
    rule_based = RuleBasedPolicy(level, rules)
    policy: RuleBasedPolicy | InterceptPolicy = (
        rule_based if predictor is None else InterceptPolicy(level, rules, predictor)
    )
    env_info = BuildInfo.from_env()
    info = BuildInfo(
        build=env_info.build if build is None else build,
        commit=env_info.commit,
        model_version=MODEL_VERSION if predictor is None else predictor.model_version,
    )
    config_hash = load_config_hash() if config_hash is None else config_hash
    events = EventLog(SERVICE, info) if events is None else events
    _ = rule_based.patrol_points, rule_based.region  # derive once at startup, not on the first decision
    if predictor is not None:
        predictor.predict((), 1, min(rule_based.region))  # warm the model up before the first real decision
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

    def decide_with_rule_based_rescue(observation: Observation, req: DecisionRequest) -> Decision:
        """The served policy's decision; if the model fails on it, the rule-based one."""
        if policy is rule_based:
            return rule_based.decide(observation)
        try:
            return policy.decide(observation)
        except Exception as exc:
            events.error(
                "ML decision failed; this decision is rule-based",
                exc,
                game_id=req.game_id,
                source=req.source,
                bot_style=req.bot_style,
            )
            return rule_based.decide(observation)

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

        observation = Observation(
            tick=req.tick,
            minotaur=here,
            idle_ticks=req.idle_ticks,
            sighting=_cell(req.sighting),
            noise=_cell(req.noise),
            memory=req.memory,
        )
        decision = decide_with_rule_based_rescue(observation, req)
        response = DecisionResponse(
            move=None if decision.move is None else decision.move.name.lower(),
            mode=decision.mode,
            predicted_exit=decision.predicted_exit,
            exit_confidence=decision.exit_confidence,
            intercept_cell=None if decision.intercept_cell is None else list(decision.intercept_cell),
            model_version=decision.model_version,
            memory=decision.memory,
        )
        events.emit(
            "minotaur_decision",
            game_id=req.game_id,
            source=req.source,
            bot_style=req.bot_style,
            decision_model_version=response.model_version,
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
