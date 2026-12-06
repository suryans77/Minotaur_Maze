"""Play one game over the game WebSocket, exactly as a browser does (SRS Appendix E).

The bot sends ``start`` with its style as both nickname and ``bot_style``,
then after every ``state`` the keys to hold for the next tick. A game is
*complete* when the server sends ``end`` and closes normally (1000).

**Late inputs.** The server applies the keys it holds at each tick boundary
(Appendix E). Keys the bot sends after a ``state`` are meant for the next
tick; if they arrive after that tick's boundary, the server applies the keys
held before them, and the bot's move on that tick is not the one its policy
chose. The protocol does not report that, but the bot can see it: on a tick
where it moved, the move must match the keys it last sent. A move in another
direction, or two cells while it was walking, counts in ``late_inputs``.
With real 100 ms ticks this practically never happens; it is how the dataset
generator shows that sped-up ticks (``GAME_TIME_SCALE``) did not change how a
bot played. Ticks where the bot did not move prove nothing either way and are
not counted.
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass

import websockets

from simbots.bots import BOTS, DIRECTIONS

GAME_TIMEOUT_SECONDS = 120.0


@dataclass
class GameResult:
    style: str
    result: str | None  # escaped, caught, timeout, abandoned; None if the game never ended
    ticks: int = 0
    duration_s: float = 0.0
    close_code: int | None = None
    error: str | None = None
    wall_seconds: float = 0.0
    game_id: str | None = None  # from ``welcome``: the id every event of this game carries
    seed: int | None = None  # the bot's random seed (only random_walker draws from it)
    late_inputs: int = 0  # moves that did not match the keys last sent (module docstring)

    @property
    def complete(self) -> bool:
        return self.result is not None and self.close_code == 1000 and self.error is None

    def as_dict(self) -> dict:
        return {**asdict(self), "complete": self.complete}


def applied_move(before: Sequence[int], after: Sequence[int]) -> tuple[str | None, int]:
    """The direction and number of cells the player moved between two states;
    ``(None, 0)`` if it did not move. A diagonal move is ``("?", n)``."""
    dx, dy = after[0] - before[0], after[1] - before[1]
    if dx == dy == 0:
        return None, 0
    if dx and dy:
        return "?", abs(dx) + abs(dy)
    for name, (ux, uy) in DIRECTIONS.items():
        if (ux, uy) == ((dx > 0) - (dx < 0), (dy > 0) - (dy < 0)):
            return name, abs(dx) + abs(dy)
    return "?", abs(dx) + abs(dy)  # unreachable


def is_late(keys: tuple[str | None, bool], moved: str | None, cells: int) -> bool:
    """Whether a move cannot have come from ``keys``, the keys last sent."""
    if moved is None:
        return False
    direction, running = keys
    return moved != direction or (cells > 1 and not running)


async def play(url: str, style: str, seed: int | None = None, timeout: float = GAME_TIMEOUT_SECONDS) -> GameResult:
    rng = random.Random(seed)
    result = GameResult(style=style, result=None, seed=seed)
    started = time.monotonic()
    try:
        async with asyncio.timeout(timeout):
            async with websockets.connect(url, max_size=2**20, open_timeout=10) as ws:
                await ws.send(json.dumps({"type": "start", "nickname": style, "bot_style": style}))
                welcome = json.loads(await ws.recv())
                if welcome.get("type") != "welcome":
                    result.error = f"expected welcome, got {welcome}"
                    return result
                result.game_id = welcome.get("game_id")
                bot = BOTS[style](welcome, rng)
                held: tuple[str | None, bool] | None = None
                position = welcome["player"]
                async for raw in ws:
                    message = json.loads(raw)
                    kind = message.get("type")
                    if kind == "state":
                        moved, cells = applied_move(position, message["player"])
                        position = message["player"]
                        if is_late(held or (None, False), moved, cells):
                            result.late_inputs += 1
                        keys = bot.act(message)
                        if keys != held:  # send only changes, as a browser does
                            held = keys
                            try:
                                await ws.send(json.dumps({"type": "input", "direction": keys[0], "running": keys[1]}))
                            except websockets.ConnectionClosed:
                                # The game ended on this very tick and the server has
                                # already closed: keys sent now are moot. The `end`
                                # message is still buffered; keep reading it.
                                pass
                    elif kind == "end":
                        result.result = message["result"]
                        result.ticks = message["tick"]
                        result.duration_s = message["duration_s"]
                    elif kind == "error":
                        result.error = message.get("message", "error")
                result.close_code = ws.close_code
    except TimeoutError:
        result.error = f"no end within {timeout:.0f} s"
    except websockets.ConnectionClosed as exc:  # closed with an error code (1008, 1011 ...)
        result.close_code = exc.rcvd.code if exc.rcvd is not None else None
        result.error = f"closed: {exc}"
    except (OSError, websockets.WebSocketException) as exc:
        result.error = f"{type(exc).__name__}: {exc}"
    finally:
        result.wall_seconds = round(time.monotonic() - started, 2)
    return result
