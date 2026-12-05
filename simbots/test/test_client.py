"""The bot client against a scripted server speaking the Appendix E protocol."""

from __future__ import annotations

import asyncio
import json

import websockets
from mazecore.testing import TOY_GRID

from simbots.client import play

WELCOME = {
    "type": "welcome",
    "game_id": "g",
    "build": "1",
    "model_version": "rule-based",
    "tick_rate": 10,
    "max_ticks": 450,
    "maze": {"width": len(TOY_GRID[0]), "height": len(TOY_GRID), "grid": list(TOY_GRID)},
    "exits": [{"id": 0, "cell": [1, 1]}, {"id": 1, "cell": [7, 5]}],
    "active_exit": 1,
    "safe_zones": [[[1, 1]], [[7, 5]]],
    "player": [3, 3],
    "minotaur": None,
}


async def scripted_game(final_close: int = 1000, received: list | None = None):
    async def handler(ws):
        start = json.loads(await ws.recv())
        if received is not None:
            received.append(start)
        await ws.send(json.dumps(WELCOME))
        await ws.send(json.dumps({"type": "state", "tick": 1, "elapsed_s": 0.1, "player": [4, 3],
                                  "running": False, "minotaur": None}))  # fmt: skip
        await ws.send(json.dumps({"type": "end", "result": "escaped", "tick": 1, "duration_s": 0.1,
                                  "exit_used": 1, "catch_cell": None}))  # fmt: skip
        await ws.close(final_close)  # immediately, as the server does after `end`

    async with websockets.serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        return await play(f"ws://127.0.0.1:{port}/ws", "exit_rusher", seed=1, timeout=5)


def test_a_game_that_ends_while_the_bot_replies_is_complete():
    received = []
    result = asyncio.run(scripted_game(received=received))
    assert result.complete, result
    assert (result.result, result.ticks, result.close_code) == ("escaped", 1, 1000)
    assert received == [{"type": "start", "nickname": "exit_rusher", "bot_style": "exit_rusher"}]


def test_an_abnormal_close_is_not_complete():
    result = asyncio.run(scripted_game(final_close=1011))
    assert not result.complete and result.close_code == 1011


def test_an_unreachable_server_is_reported():
    result = asyncio.run(play("ws://127.0.0.1:9/ws", "random_walker", timeout=3))
    assert not result.complete and result.error
