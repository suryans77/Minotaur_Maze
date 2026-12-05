"""The game WebSocket end to end (SRS Appendix E, FR-G-11 to FR-G-19, FR-D-18).

Real app, real tick loop (2 ms ticks instead of 100 ms), and an in-process
decider that runs the same policy and schema as the minotaur service.
"""

from __future__ import annotations

import time
from dataclasses import replace

import pytest
from conftest import EventStream, make_app
from fakes import ExplodingDecider, FailingDecider
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

START = {"type": "start", "nickname": "  ana  "}


def play(ws, inputs=None) -> tuple[dict, list[dict], dict, int]:
    """Read a whole game: welcome, the states, end, and the close code."""
    ws.send_json(START if inputs is None else inputs)
    welcome = ws.receive_json()
    states = []
    while True:
        message = ws.receive_json()
        if message["type"] == "end":
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            return welcome, states, message, closed.value.code
        states.append(message)


def wait_for(condition, timeout=3.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not reached in time"
        time.sleep(0.01)


@pytest.fixture
def short_rules(rules):
    return replace(rules, max_duration_seconds=3.0)  # 30 ticks


@pytest.fixture
def game_client(level, short_rules, stream):
    with TestClient(make_app(level, short_rules, stream)) as client:
        yield client


# For tests that need the game still running while the client acts (a second
# start, a disconnect, a flood): 50 ms ticks, so even a quick catch takes far
# longer than the client's burst of messages.
SLOW_TICK = 0.05


@pytest.fixture
def slow_client(level, short_rules, stream):
    with TestClient(make_app(level, short_rules, stream, tick_interval=SLOW_TICK)) as client:
        yield client


def test_a_whole_game(game_client, stream: EventStream, short_rules):
    with game_client.websocket_connect("/ws") as ws:
        welcome, states, end, code = play(ws)
    assert welcome["type"] == "welcome" and welcome["build"] == "77"
    assert welcome["model_version"] == "rule-based"
    assert welcome["tick_rate"] == 10 and welcome["max_ticks"] == 30
    assert len(welcome["maze"]["grid"]) == welcome["maze"]["height"]
    assert [e["id"] for e in welcome["exits"]] == [0, 1, 2] and len(welcome["safe_zones"]) == 3
    assert [s["tick"] for s in states] == list(range(1, len(states) + 1))
    assert end["result"] in ("caught", "timeout") and end["tick"] == len(states)
    assert code == 1000

    (start,) = stream.events("game_start")
    assert start["player_nick"] == "ana" and start["source"] == "human" and start["bot_style"] is None
    steps = stream.events("step")
    assert len(steps) == len(states)
    for step, state in zip(steps, states, strict=True):  # the client sees exactly what the rules allow
        assert (state["minotaur"] is not None) == step["minotaur_seen"]
        if state["minotaur"] is not None:
            assert state["minotaur"] == [step["minotaur_x"], step["minotaur_y"]]
    (game_end,) = stream.events("game_end")
    assert game_end["result"] == end["result"] and game_end["duration_s"] == end["duration_s"]
    assert len(stream.events("prediction_outcome")) == 10
    assert all(not o["from_fallback"] for o in stream.events("prediction_outcome"))


def test_a_bot_game_is_tagged(game_client, stream):
    with game_client.websocket_connect("/ws") as ws:
        play(ws, {"type": "start", "nickname": "exit_rusher", "bot_style": "exit_rusher"})
    tagged = [e for e in stream.events() if "game_id" in e]
    assert tagged and all(e["source"] == "bot" and e["bot_style"] == "exit_rusher" for e in tagged)


def test_input_moves_the_player(game_client):
    with game_client.websocket_connect("/ws") as ws:
        ws.send_json(START)
        welcome = ws.receive_json()
        for direction in ("up", "right", "down", "left"):
            ws.send_json({"type": "input", "direction": direction, "running": False})
            seen = {tuple(ws.receive_json()["player"]) for _ in range(3)}
            if seen != {tuple(welcome["player"])}:
                return
        pytest.fail("the player never moved")


@pytest.mark.parametrize(
    "first",
    [
        "not json",
        '{"type": "move"}',
        '{"type": "input", "direction": "up", "running": false}',  # input before start
        '{"type": "start", "nickname": ""}',
        '{"type": "start", "nickname": "ana", "admin": true}',
        '{"type": "start", "nickname": "ana", "bot_style": "cheater"}',
        '{"type": "start", "nickname": "' + "x" * 2000 + '"}',
    ],
)
def test_a_bad_first_message_is_a_violation(game_client, stream, first):
    with game_client.websocket_connect("/ws") as ws:
        ws.send_text(first)
        assert ws.receive_json()["type"] == "error"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 1008
    assert stream.events("game_start") == []


def test_a_binary_frame_is_a_violation(game_client):
    with game_client.websocket_connect("/ws") as ws:
        ws.send_bytes(b"\x00\x01")
        assert ws.receive_json()["type"] == "error"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 1008


def test_a_second_start_abandons_the_game(slow_client, stream):
    with slow_client.websocket_connect("/ws") as ws:
        ws.send_json(START)
        ws.receive_json()
        ws.send_json(START)
        while ws.receive_json()["type"] != "error":
            pass
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 1008
    wait_for(lambda: stream.events("game_end"))
    assert stream.events("game_end")[0]["result"] == "abandoned"


def test_disconnect_abandons_the_game_once(slow_client, stream):
    with slow_client.websocket_connect("/ws") as ws:
        ws.send_json(START)
        ws.receive_json()
        for _ in range(3):
            ws.receive_json()
    wait_for(lambda: stream.events("game_end"))
    time.sleep(0.05)
    (end,) = stream.events("game_end")
    assert end["result"] == "abandoned"
    assert len(stream.events("step")) == round(end["duration_s"] * 10)  # FR-G-19
    assert slow_client.app.state.server.registry.active_games == 0


def test_flooding_is_a_violation(slow_client, stream):
    with slow_client.websocket_connect("/ws") as ws:
        ws.send_json(START)
        ws.receive_json()
        for i in range(150):
            ws.send_json({"type": "input", "direction": "up" if i % 2 else None, "running": False})
        while (message := ws.receive_json())["type"] != "error":
            pass
        assert "messages in one second" in message["message"]
    wait_for(lambda: stream.events("game_end"))
    assert stream.events("game_end")[0]["result"] == "abandoned"


def test_fast_tapping_is_coalesced_not_punished(slow_client, stream):
    with slow_client.websocket_connect("/ws") as ws:
        ws.send_json(START)
        ws.receive_json()
        for i in range(60):  # over the 20/s tap limit, under the 100/s flood limit
            ws.send_json({"type": "input", "direction": "left" if i % 2 else None, "running": False})
        _, _, end, code = play_rest(ws)
    assert code == 1000 and end["result"] in ("caught", "timeout", "escaped")


def play_rest(ws):
    states = []
    while True:
        message = ws.receive_json()
        assert message["type"] != "error", message
        if message["type"] == "end":
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            return None, states, message, closed.value.code
        states.append(message)


@pytest.mark.parametrize("decider", [FailingDecider("deadline"), FailingDecider("error"), ExplodingDecider()])
def test_the_game_survives_a_failing_minotaur_service(level, short_rules, decider):
    stream = EventStream()
    with TestClient(make_app(level, short_rules, stream, decider=decider)) as client:
        with client.websocket_connect("/ws") as ws:
            _, states, end, code = play(ws)
    assert code == 1000
    fallbacks = stream.events("fallback")
    assert len(fallbacks) == len(states)  # every tick fell back, and the game still finished
    assert {f["reason"] for f in fallbacks} == {"error" if decider.failure != "deadline" else "deadline"}
    assert all(o["from_fallback"] for o in stream.events("prediction_outcome"))


# --- draining (FR-D-18) ---------------------------------------------------------------------


@pytest.fixture
def drain_client(level, short_rules, stream):
    app = make_app(
        level, short_rules, stream, internal_hosts=frozenset({"testclient"}), tick_interval=SLOW_TICK
    )
    with TestClient(app) as client:
        yield client


def test_internal_endpoints_are_loopback_only(game_client):
    assert game_client.post("/internal/drain").status_code == 403
    assert game_client.get("/internal/games").status_code == 403
    assert game_client.get("/ready").status_code == 200


def test_draining_refuses_new_games_but_finishes_running_ones(drain_client, stream):
    with drain_client.websocket_connect("/ws") as running:
        running.send_json(START)
        running.receive_json()
        running.receive_json()  # tick 1 is under way
        assert drain_client.post("/internal/drain").json() == {"draining": True, "active_games": 1}
        assert drain_client.get("/ready").status_code == 503
        assert drain_client.get("/internal/games").json() == {"draining": True, "active_games": 1}

        with drain_client.websocket_connect("/ws") as refused:
            refused.send_json(START)
            assert refused.receive_json()["type"] == "error"
            with pytest.raises(WebSocketDisconnect) as closed:
                refused.receive_json()
        assert closed.value.code == 1013

        _, _, end, code = play_rest(running)
    assert code == 1000 and end["result"] in ("caught", "timeout", "escaped")
    assert drain_client.get("/internal/games").json()["active_games"] == 0
    assert len(stream.events("game_start")) == 1


# --- HTTP ------------------------------------------------------------------------------------


def test_api_info(game_client, stream):
    response = game_client.get("/api/info")
    assert response.status_code == 200
    assert response.json() == {
        "service": "game",
        "build": "77",
        "commit": "abc123",
        "model_version": "rule-based",
    }
    assert response.headers["cache-control"] == "no-store"
    assert [e["path"] for e in stream.events("http_request")] == ["/api/info"]


def test_probes_are_not_logged(game_client, stream):
    game_client.get("/health")
    game_client.get("/ready")
    assert stream.events("http_request") == []
