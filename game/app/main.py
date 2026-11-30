"""FastAPI game server: Phase 1 placeholder.

What exists now:

* ``GET /``: the Phase 1 placeholder page with the build number, commit and
  model version (``app.placeholder``). Replaced by the game page in Phase 2.
* ``GET /health``: liveness check for Docker and Kubernetes probes (FR-D-04).
* ``WS /ws``: accepts a connection, tracks it, and cleans up when the client
  disconnects.
* Every HTTP request except ``/health`` is written as an Appendix B
  ``http_request`` event, and unhandled request errors as ``error`` events
  (``app.eventlog``). WebSocket traffic is not logged per message.

What does not exist yet: the game loop, player movement, the Minotaur, and
the WebSocket message protocol. Gameplay messages arrive in a later phase
(Build Plan, Phase 2). Until then the server reads and discards anything a
client sends. The server is authoritative (SRS 2.4): client messages are
inputs only, and nothing a client sends can change server state.

Run from ``game/`` with ``uv run uvicorn app.main:app --reload``.
"""

from __future__ import annotations

import logging
import time

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import HTMLResponse

from app import __version__
from app.buildinfo import BuildInfo
from app.eventlog import EventLog
from app.placeholder import render_page

logger = logging.getLogger("game")
SERVICE = "game"
# Kubernetes probes hit these every few seconds; logging them would bury real traffic.
UNLOGGED_PATHS = frozenset({"/health"})


class ConnectionRegistry:
    """The WebSocket connections that are currently open on this server."""

    def __init__(self) -> None:
        self._active: set[WebSocket] = set()

    def add(self, websocket: WebSocket) -> None:
        self._active.add(websocket)

    def discard(self, websocket: WebSocket) -> None:
        self._active.discard(websocket)

    def __len__(self) -> int:
        return len(self._active)


def create_app(info: BuildInfo | None = None, events: EventLog | None = None) -> FastAPI:
    info = BuildInfo.from_env() if info is None else info
    events = EventLog(SERVICE, info) if events is None else events

    app = FastAPI(title="Minotaur Maze game server", version=__version__)
    app.state.connections = ConnectionRegistry()
    app.state.build_info = info
    app.state.events = events

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        """One ``http_request`` event per request except health probes, and an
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

    @app.websocket("/ws")
    async def game_socket(websocket: WebSocket) -> None:
        connections: ConnectionRegistry = websocket.app.state.connections
        # Register before accepting, so the connection is counted by the time
        # the client sees the handshake complete.
        connections.add(websocket)
        try:
            await websocket.accept()
            logger.info("websocket connected (%d open)", len(connections))
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    break
                # Phase 0: no gameplay protocol yet, so client input is discarded.
        finally:
            connections.discard(websocket)
            logger.info("websocket disconnected (%d open)", len(connections))

    return app


app = create_app()
