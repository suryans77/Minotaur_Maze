"""Play one game over the game WebSocket, exactly as a browser does (SRS Appendix E).

The bot sends ``start`` with its style as both nickname and ``bot_style``,
then after every ``state`` the keys to hold for the next tick. A game is
*complete* when the server sends ``end`` and closes normally (1000).
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from dataclasses import asdict, dataclass

import websockets

from simbots.bots import BOTS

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

    @property
    def complete(self) -> bool:
        return self.result is not None and self.close_code == 1000 and self.error is None

    def as_dict(self) -> dict:
        return {**asdict(self), "complete": self.complete}


async def play(url: str, style: str, seed: int | None = None, timeout: float = GAME_TIMEOUT_SECONDS) -> GameResult:
    rng = random.Random(seed)
    result = GameResult(style=style, result=None)
    started = time.monotonic()
    try:
        async with asyncio.timeout(timeout):
            async with websockets.connect(url, max_size=2**20, open_timeout=10) as ws:
                await ws.send(json.dumps({"type": "start", "nickname": style, "bot_style": style}))
                welcome = json.loads(await ws.recv())
                if welcome.get("type") != "welcome":
                    result.error = f"expected welcome, got {welcome}"
                    return result
                bot = BOTS[style](welcome, rng)
                held: tuple[str | None, bool] | None = None
                async for raw in ws:
                    message = json.loads(raw)
                    kind = message.get("type")
                    if kind == "state":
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
