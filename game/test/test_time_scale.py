"""GAME_TIME_SCALE (Build Plan, Phase 3: "a headless bot runner that plays fast
with sped-up ticks").

The time scale shortens only the wall-clock wait between ticks. These tests
show that it changes nothing else: the same seeds and the same inputs give
the same game, tick by tick, at the real pace and at the accelerated one.
"""

from __future__ import annotations

import random
from dataclasses import replace

import pytest
from conftest import EventStream, make_app
from fakes import PolicyDecider
from fastapi.testclient import TestClient
from mazecore import graph as g
from mazecore.buildinfo import BuildInfo
from mazecore.eventlog import EventLog
from mazecore.maze import walkable_graph

from app.main import MAX_TIME_SCALE, create_app, tick_interval_for, time_scale_from_env

DIRECTIONS = {"up": (0, -1), "right": (1, 0), "down": (0, 1), "left": (-1, 0)}
# Events written at a wall-clock moment: everything but these must match.
WALL_CLOCK_FIELDS = ("ts", "game_id")


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, 1.0),
        ({"GAME_TIME_SCALE": ""}, 1.0),
        ({"GAME_TIME_SCALE": "4"}, 4.0),
        ({"GAME_TIME_SCALE": " 2.5 "}, 2.5),
    ],
)
def test_time_scale_from_env(env, expected):
    assert time_scale_from_env(env) == expected


@pytest.mark.parametrize("raw", ["0", "0.5", "-2", "11", "nan", "inf", "fast"])
def test_time_scale_out_of_range_is_refused(raw):
    with pytest.raises(ValueError, match="GAME_TIME_SCALE"):
        time_scale_from_env({"GAME_TIME_SCALE": raw})


def test_tick_interval():
    assert tick_interval_for(10) == pytest.approx(0.1)
    assert tick_interval_for(10, 4) == pytest.approx(0.025)
    assert tick_interval_for(10, MAX_TIME_SCALE) == pytest.approx(0.01)


def test_env_sets_only_the_wall_clock_pace(level, rules, stream, monkeypatch):
    """Through create_app: the welcome a client sees (tick_rate, max_ticks)
    is unchanged; only the server's wait between ticks is shorter."""
    monkeypatch.setenv("GAME_TIME_SCALE", "4")
    info = BuildInfo(build="77", commit="abc123", model_version="none")
    decider = PolicyDecider(level, rules)
    events = EventLog("game", info, stream=stream, model_version=lambda: decider.model_label)
    app = create_app(info, events, decider=decider, level=level, rules=rules)
    assert app.state.server.tick_interval == pytest.approx(0.025)
    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "start", "nickname": "pace"})
        welcome = ws.receive_json()
    assert welcome["tick_rate"] == rules.tick_rate == 10
    assert welcome["max_ticks"] == rules.max_ticks


def test_invalid_env_stops_startup(level, rules, stream, monkeypatch):
    monkeypatch.setenv("GAME_TIME_SCALE", "100")
    with pytest.raises(ValueError, match="GAME_TIME_SCALE"):
        make_app(level, rules, stream, tick_interval=None)


def scripted_game(level, rules, tick_interval: float, seed: int) -> list[dict]:
    """One game with a fixed server seed and a deterministic player that
    answers every state at once with the shortest-route direction to the
    active exit (running on every third tick). Returns its events."""
    stream = EventStream()
    app = make_app(level, rules, stream, tick_interval=tick_interval, rng_factory=lambda: random.Random(seed))
    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "start", "nickname": "lockstep", "bot_style": "exit_rusher"})
        welcome = ws.receive_json()
        graph = walkable_graph(welcome["maze"]["grid"])
        goal = tuple(next(e["cell"] for e in welcome["exits"] if e["id"] == welcome["active_exit"]))
        to_goal = g.bfs_distances(graph, goal)
        while True:
            message = ws.receive_json()
            if message["type"] == "end":
                break
            here = tuple(message["player"])
            direction = None
            for name, (dx, dy) in DIRECTIONS.items():
                if to_goal.get((here[0] + dx, here[1] + dy), 1 << 30) < to_goal.get(here, 0):
                    direction = name
                    break
            ws.send_json({"type": "input", "direction": direction, "running": message["tick"] % 3 == 0})
    return [{k: v for k, v in e.items() if k not in WALL_CLOCK_FIELDS} for e in stream.events()]


@pytest.mark.parametrize("seed", [3, 11])
def test_accelerated_game_is_the_same_game(level, rules, seed):
    """Real pace (100 ms ticks) against GAME_TIME_SCALE=4 (25 ms ticks): same
    events in the same order with the same values, apart from timestamps."""
    short = replace(rules, max_duration_seconds=3.0)  # 30 ticks, so the real-pace game takes at most 3 s
    real = scripted_game(level, short, tick_interval_for(short.tick_rate, 1.0), seed)
    fast = scripted_game(level, short, tick_interval_for(short.tick_rate, 4.0), seed)
    assert [e["event"] for e in real] == [e["event"] for e in fast]
    assert real == fast
    (end,) = [e for e in fast if e["event"] == "game_end"]
    steps = [e for e in fast if e["event"] == "step"]
    assert end["duration_s"] == len(steps) / short.tick_rate  # logical time, not wall-clock
    assert not [e for e in fast if e["event"] == "fallback"]
