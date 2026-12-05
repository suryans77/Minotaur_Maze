"""The WebSocket runtime: one connection plays one game at 10 ticks per second
(SRS FR-G-12, FR-G-19, FR-D-18, Appendix E).

Per connection:

1. Wait for ``start`` (the first message). A draining server refuses it with
   an ``error`` and close code 1013; no game is created.
2. Create the ``GameSession`` and send ``welcome``.
3. Run two tasks: a reader that keeps the held keys up to date and enforces
   the protocol, and the tick loop. Right after each tick the loop sends the
   decision request for the next one, so the 50 ms deadline overlaps the
   wait for the next tick boundary.
4. At every tick boundary the loop first checks whether the game must stop:
   a closed connection or a protocol violation ends it as ``abandoned``
   without applying that tick (FR-G-19). Otherwise it applies the tick and
   sends ``state``, then ``end`` and close 1000 when the game is over.

A fault inside one game is logged as an ``error``, ends that game as
``abandoned`` and closes its connection with 1011; it never stops the loop
of any other game.

Shutdown (FR-D-18): ``drain()`` stops new games while games in progress play
to their normal end. ``abandon_all()`` is for a process that must exit: every
game still running ends as ``abandoned`` at its next tick boundary and its
connection is closed with 1001.
"""

from __future__ import annotations

import asyncio
import random
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket
from mazecore.buildinfo import BuildInfo
from mazecore.eventlog import EventLog
from mazecore.policy import RuleBasedPolicy

from app.decider import Decider
from app.protocol import (
    FLOOD_RATE,
    TAP_RATE,
    HeldKeys,
    Input,
    ProtocolViolation,
    RateMeter,
    Start,
    parse_frame,
)
from app.rules import Rules
from app.session import ERROR, DecisionOutcome, GameSession

CLOSE_NORMAL, CLOSE_GOING_AWAY, CLOSE_POLICY, CLOSE_FAULT, CLOSE_TRY_LATER = 1000, 1001, 1008, 1011, 1013


class Registry:
    """Open connections and games in progress on this server, and its drain state."""

    def __init__(self) -> None:
        self.connections: set[Any] = set()
        self.games: set[asyncio.Task] = set()
        self.draining = False
        self.exiting = False

    def __len__(self) -> int:
        return len(self.connections)

    @property
    def active_games(self) -> int:
        return len(self.games)

    def drain(self) -> None:
        """Stop accepting new games; games in progress continue (FR-D-18)."""
        self.draining = True

    async def abandon_all(self, timeout: float = 2.0) -> None:
        """The process must exit: end every game in progress at its next tick boundary."""
        self.draining = self.exiting = True
        if self.games:
            await asyncio.wait(set(self.games), timeout=timeout)


@dataclass
class Server:
    """Everything a connection needs, shared by all games on this server."""

    rules: Rules
    policy: RuleBasedPolicy
    events: EventLog
    info: BuildInfo
    decider: Decider
    config_hash: str
    tick_interval: float
    registry: Registry = field(default_factory=Registry)
    rng_factory: Callable[[], random.Random] = random.Random

    async def decide(self, body: dict) -> DecisionOutcome:
        """Never raises: anything unexpected is an ``error`` fallback."""
        try:
            return await self.decider.decide(body)
        except Exception:
            return DecisionOutcome(None, ERROR, 0.0)

    def new_session(self, start: Start) -> GameSession:
        return GameSession(
            game_id=uuid.uuid4().hex,
            rules=self.rules,
            policy=self.policy,
            events=self.events,
            config_hash=self.config_hash,
            nickname=start.nickname,
            bot_style=start.bot_style,
            rng=self.rng_factory(),
        )


class Connection:
    def __init__(self, websocket: WebSocket) -> None:
        self.ws = websocket
        self.closed = False
        self.keys = HeldKeys()
        self.meter = RateMeter()
        self._send_lock = asyncio.Lock()

    async def receive(self) -> Start | Input | None:
        """The next client message, or ``None`` once the client has gone."""
        message = await self.ws.receive()
        if message["type"] == "websocket.disconnect":
            self.closed = True
            return None
        return parse_frame(message.get("text"), message.get("bytes"))

    async def send(self, message: dict[str, Any]) -> None:
        if self.closed:
            return
        async with self._send_lock:
            try:
                await self.ws.send_json(message)
            except Exception:
                self.closed = True

    async def close(self, code: int) -> None:
        if self.closed:
            return
        self.closed = True
        async with self._send_lock:
            try:
                await self.ws.close(code=code)
            except Exception:
                pass

    async def fail(self, code: int, message: str) -> None:
        await self.send({"type": "error", "message": message})
        await self.close(code)


async def serve(websocket: WebSocket, server: Server) -> None:
    """Handle one WebSocket connection from accept to close."""
    registry = server.registry
    registry.connections.add(websocket)
    try:
        await websocket.accept()
        conn = Connection(websocket)
        try:
            first = await conn.receive()
        except ProtocolViolation as violation:
            await conn.fail(CLOSE_POLICY, str(violation))
            return
        if first is None:
            return
        conn.meter.hit()
        if not isinstance(first, Start):
            await conn.fail(CLOSE_POLICY, "the first message must be start")
            return
        if registry.draining:
            await conn.fail(CLOSE_TRY_LATER, "the server is shutting down; try again")
            return
        session = server.new_session(first)
        await conn.send(session.welcome(server.info.build, server.decider.model_label))
        task = asyncio.current_task()
        assert task is not None
        registry.games.add(task)
        reader = asyncio.create_task(read_inputs(conn))
        try:
            await run_game(conn, session, server)
        finally:
            reader.cancel()
            registry.games.discard(task)
    except Exception as exc:  # a fault outside a game: log it, never crash the server
        server.events.error("websocket handler failed", exc)
    finally:
        registry.connections.discard(websocket)


async def read_inputs(conn: Connection) -> None:
    """Keep the held keys up to date; close the connection on a protocol violation."""
    while not conn.closed:
        try:
            message = await conn.receive()
        except ProtocolViolation as violation:
            await conn.fail(CLOSE_POLICY, str(violation))
            return
        except Exception:  # the socket is gone
            conn.closed = True
            return
        if message is None:
            return
        count = conn.meter.hit()
        if count > FLOOD_RATE:
            await conn.fail(CLOSE_POLICY, f"more than {FLOOD_RATE} messages in one second")
            return
        if isinstance(message, Start):
            await conn.fail(CLOSE_POLICY, "start may be sent only once")
            return
        conn.keys.update(message, register_tap=count <= TAP_RATE)


async def run_game(conn: Connection, session: GameSession, server: Server) -> None:
    """The tick loop for one game."""
    loop = asyncio.get_running_loop()
    interval = server.tick_interval
    next_at = loop.time()
    pending = asyncio.create_task(server.decide(session.decision_request()))
    try:
        while True:
            next_at += interval
            delay = next_at - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            elif delay < -interval:
                next_at = loop.time()  # fell behind: do not burst to catch up
            if conn.closed or server.registry.exiting:
                session.abandon()  # FR-G-19: this tick is not applied
                await conn.close(CLOSE_GOING_AWAY)
                return
            decision = session.resolve(await pending)
            # A tap is consumed only on a tick the player can move, so it is never lost.
            keys = conn.keys.take() if session.player_moves_next() else conn.keys.held()
            tick = session.apply(decision, keys)
            await conn.send(tick.state)
            if tick.ended:
                await conn.send(session.end_message())
                await conn.close(CLOSE_NORMAL)
                return
            pending = asyncio.create_task(server.decide(session.decision_request()))
    except asyncio.CancelledError:
        # The handler itself was cancelled (server shutting down, or the ASGI
        # server dropped the task with the connection): the game still ends,
        # and still gets exactly one game_end.
        session.abandon()
        raise
    except Exception as exc:  # a server fault in this game only
        session.error("game loop failed", exc)
        session.abandon()
        await conn.fail(CLOSE_FAULT, "server fault")
    finally:
        if not pending.done():
            pending.cancel()
