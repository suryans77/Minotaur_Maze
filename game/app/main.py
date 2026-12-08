"""FastAPI game server: the authoritative game (SRS 2.4, 3, Appendix E).

* ``WS /ws``: one connection plays one game at 10 ticks per second
  (``app.runtime``, ``app.session``, Appendix E).
* ``GET /api/info``: service, build, commit and the current model label, so
  the post-deploy smoke test can check the game server itself runs the new
  build (Appendix E, "HTTP companion"). Logged as ``http_request``.
* ``GET /health``: liveness (FR-D-04). ``GET /ready``: readiness, 503 while
  draining. Neither is logged.
* ``POST /internal/drain`` and ``GET /internal/games``: used by the pod's
  ``preStop`` hook to stop new games and wait for games in progress to end
  (FR-D-18). Accepted only from the pod itself (loopback); the Ingress and
  the frontend's nginx route only ``/ws`` and ``/api/`` here anyway.
* ``GET /``: the Phase 1 build page, kept as a direct check of the game
  server; players load the frontend.

Every HTTP request except the probes is written as an Appendix B
``http_request`` event, and unhandled request errors as ``error`` events.

Run from ``game/`` with ``uv run python -m app.serve`` (or uvicorn for
development). ``MINOTAUR_URL`` points at the minotaur service.

``GAME_TIME_SCALE`` (default 1) is for the headless dataset generator only
(Build Plan, Phase 3): it shortens the wall-clock wait between ticks and
nothing else. Every rule is counted in ticks (speeds, memory, anti-camping,
``max_ticks``) and ``duration_s`` is ticks divided by ``tick_rate``, so a game
plays exactly the same tick by tick; only the ``ts`` of its events are closer
together. The player-facing Deployment never sets it; ``k8s/datagen.yaml``
does.
"""

from __future__ import annotations

import asyncio
import os
import random
import time
from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import HTMLResponse, JSONResponse
from mazecore.buildinfo import BuildInfo
from mazecore.confighash import config_hash as load_config_hash
from mazecore.eventlog import EventLog
from mazecore.maze import Level, load_level
from mazecore.policy import RuleBasedPolicy
from mazecore.settings import RuleSettings, load_rule_settings
from mazecore.spawn import validate_minotaur_starts

from app import __version__
from app.decider import Decider, MinotaurClient
from app.placeholder import render_page
from app.rules import Rules
from app.runtime import Registry, Server, serve

SERVICE = "game"
DEFAULT_MINOTAUR_URL = "http://minotaur:8000"
# Probes hit these every few seconds; logging them would bury real traffic.
UNLOGGED_PATHS = frozenset({"/health", "/ready", "/internal/games"})
LOOPBACK = frozenset({"127.0.0.1", "::1"})
# GAME_TIME_SCALE bounds. Above 10 a tick (10 ms) gets close to the decision
# round trip, and the loop would be paced by the minotaur service instead.
MAX_TIME_SCALE = 10.0


def time_scale_from_env(env: Mapping[str, str] | None = None) -> float:
    """``GAME_TIME_SCALE`` as a number in [1, MAX_TIME_SCALE]; 1 when unset.

    Anything else is refused at startup rather than guessed at: a typo must
    never silently change the pace of a game server."""
    raw = (os.environ if env is None else env).get("GAME_TIME_SCALE", "").strip()
    if not raw:
        return 1.0
    try:
        scale = float(raw)
    except ValueError:
        raise ValueError(f"GAME_TIME_SCALE must be a number, got {raw!r}") from None
    if not 1.0 <= scale <= MAX_TIME_SCALE:  # also rejects nan
        raise ValueError(f"GAME_TIME_SCALE must be between 1 and {MAX_TIME_SCALE:g}, got {raw!r}")
    return scale


def tick_interval_for(tick_rate: int, time_scale: float = 1.0) -> float:
    """Wall-clock seconds between ticks. ``tick_rate`` stays the game's
    logical rate (``welcome.tick_rate``, ``duration_s``); only the wait shrinks."""
    return 1.0 / (tick_rate * time_scale)


def create_app(
    info: BuildInfo | None = None,
    events: EventLog | None = None,
    *,
    decider: Decider | None = None,
    level: Level | None = None,
    rules: RuleSettings | None = None,
    config_hash: str | None = None,
    tick_interval: float | None = None,
    rng_factory: Callable[[], random.Random] = random.Random,
    internal_hosts: frozenset[str] = LOOPBACK,
) -> FastAPI:
    info = BuildInfo.from_env() if info is None else info
    level = load_level() if level is None else level
    rules = load_rule_settings() if rules is None else rules
    violations = validate_minotaur_starts(level, rules.min_start_distance, rules.start_radius)
    if violations:  # FR-G-20 is part of level validation: refuse to serve an unplayable level
        raise ValueError("; ".join(v.message for v in violations))
    if decider is None:
        decider = MinotaurClient(os.environ.get("MINOTAUR_URL", "").strip() or DEFAULT_MINOTAUR_URL)
    if events is None:
        events = EventLog(SERVICE, info, model_version=lambda: decider.model_label)
    if tick_interval is None:
        tick_interval = tick_interval_for(rules.tick_rate, time_scale_from_env())
    policy = RuleBasedPolicy(level, rules)
    _ = policy.patrol_points, policy.region  # derive once at startup
    server = Server(
        rules=Rules(level, rules),
        policy=policy,
        events=events,
        info=info,
        decider=decider,
        config_hash=load_config_hash() if config_hash is None else config_hash,
        tick_interval=tick_interval,
        registry=Registry(),
        rng_factory=rng_factory,
    )

    async def check_minotaur() -> None:
        """Read the model label at startup (Appendix E). An unreachable service
        is a real fault worth an ``error`` event: every decision falls back
        until it answers (FR-M-22)."""
        problem = await decider.refresh_label()
        if problem is not None:
            events.error(
                f"minotaur service unreachable at startup; decisions fall back until it answers: {problem}"
            )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        label_task = asyncio.create_task(check_minotaur())  # never blocks startup
        yield
        label_task.cancel()
        await server.registry.abandon_all()
        await decider.aclose()

    app = FastAPI(title="Minotaur Maze game server", version=__version__, lifespan=lifespan)
    app.state.server = server
    app.state.connections = server.registry  # open WebSocket connections
    app.state.build_info = info
    app.state.events = events

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        """One ``http_request`` event per request except probes, and an
        ``error`` event for anything unhandled (SRS Appendix B)."""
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

    @app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        # no-store: a refresh after a deploy must show the new build, never a cached page.
        return HTMLResponse(render_page(info), headers={"Cache-Control": "no-store"})

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE}

    @app.get("/ready")
    async def ready() -> JSONResponse:
        draining = server.registry.draining
        return JSONResponse({"ready": not draining}, status_code=503 if draining else 200)

    @app.get("/api/info")
    async def api_info() -> JSONResponse:
        body = {
            "service": SERVICE,
            "build": info.build,
            "commit": info.commit,
            "model_version": decider.model_label,
        }
        return JSONResponse(body, headers={"Cache-Control": "no-store"})

    def internal(request: Request) -> bool:
        return request.client is not None and request.client.host in internal_hosts

    @app.post("/internal/drain")
    async def drain(request: Request) -> JSONResponse:
        if not internal(request):
            return JSONResponse({"detail": "forbidden"}, status_code=403)
        server.registry.drain()
        return JSONResponse({"draining": True, "active_games": server.registry.active_games})

    @app.get("/internal/games")
    async def games(request: Request) -> JSONResponse:
        if not internal(request):
            return JSONResponse({"detail": "forbidden"}, status_code=403)
        registry = server.registry
        return JSONResponse({"draining": registry.draining, "active_games": registry.active_games})

    @app.websocket("/ws")
    async def game_socket(websocket: WebSocket) -> None:
        await serve(websocket, server)

    return app


app = create_app()
