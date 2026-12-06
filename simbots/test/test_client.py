"""The bot client against a scripted server speaking the Appendix E protocol."""

from __future__ import annotations

import asyncio
import json

import websockets
from mazecore.testing import TOY_GRID

from simbots.client import applied_move, is_late, play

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


async def moving_game(positions: list[list[int]]):
    """A server that reports the player at ``positions`` on ticks 1, 2, ...
    and then ends the game, whatever keys the bot sends."""

    async def handler(ws):
        await ws.recv()
        await ws.send(json.dumps(WELCOME))
        for tick, cell in enumerate(positions, start=1):
            await ws.send(json.dumps({"type": "state", "tick": tick, "elapsed_s": tick / 10, "player": cell,
                                      "running": False, "minotaur": None}))  # fmt: skip
            await asyncio.sleep(0.02)  # the bot's keys arrive before the next tick
        await ws.send(json.dumps({"type": "end", "result": "timeout", "tick": len(positions),
                                  "duration_s": len(positions) / 10, "exit_used": None,
                                  "catch_cell": None}))  # fmt: skip
        await ws.close(1000)

    async with websockets.serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        return await play(f"ws://127.0.0.1:{port}/ws", "exit_rusher", seed=1, timeout=5)


def test_game_id_and_seed_are_recorded():
    result = asyncio.run(moving_game([[3, 3]]))
    assert result.game_id == "g" and result.seed == 1 and result.complete


def test_moves_that_follow_the_keys_are_not_late():
    # From (3, 3) the exit_rusher holds right and runs: two cells right is its own move.
    result = asyncio.run(moving_game([[3, 3], [5, 3], [7, 3]]))
    assert result.late_inputs == 0


def test_a_move_against_the_keys_is_late():
    # The bot asked for right; the server moved it left: the keys arrived too late.
    result = asyncio.run(moving_game([[3, 3], [2, 3]]))
    assert result.late_inputs == 1 and result.complete


def test_applied_move_and_is_late():
    assert applied_move([3, 3], [3, 3]) == (None, 0)
    assert applied_move([3, 3], [5, 3]) == ("right", 2)
    assert applied_move([3, 3], [3, 2]) == ("up", 1)
    assert applied_move([3, 3], [4, 4])[0] == "?"
    assert not is_late(("right", True), "right", 2)
    assert not is_late(("right", False), None, 0)  # no move proves nothing
    assert is_late(("right", False), "right", 2)  # ran while walking
    assert is_late(("up", False), "right", 1)
