"""The minotaur service: Appendix D decision API, health, and its events."""

from __future__ import annotations

import io
import json

import pytest
from fastapi.testclient import TestClient
from mazecore.buildinfo import BuildInfo
from mazecore.confighash import config_hash
from mazecore.eventlog import EventLog
from mazecore.maze import load_level

from app.main import app as module_app
from app.main import create_app

HASH = config_hash()


@pytest.fixture(scope="module")
def level():
    return load_level()


@pytest.fixture
def stream() -> io.StringIO:
    return io.StringIO()


@pytest.fixture
def client(stream):
    info = BuildInfo(build="12", commit="abc", model_version="rule-based")
    with TestClient(create_app(build="12", events=EventLog("minotaur", info, stream=stream))) as test_client:
        yield test_client


def events_of(stream: io.StringIO, event: str | None = None) -> list[dict]:
    records = [json.loads(line) for line in stream.getvalue().splitlines()]
    return [r for r in records if event is None or r["event"] == event]


def request_body(level, **overrides) -> dict:
    region = sorted(level.minotaur_graph())
    body = {
        "game_id": "g1",
        "source": "bot",
        "bot_style": "exit_rusher",
        "config_hash": HASH,
        "tick": 1,
        "minotaur": list(region[len(region) // 2]),
        "idle_ticks": 0,
        "sighting": None,
        "noise": None,
        "memory": None,
    }
    body.update(overrides)
    return body


def test_module_exposes_an_app_for_uvicorn():
    paths = {route.path for route in module_app.routes}
    assert {"/health", "/decide"} <= paths


def test_health_reports_service_build_model_and_config(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "minotaur",
        "build": "12",
        "model_version": "rule-based",
        "config_hash": HASH,
    }


def test_build_defaults_to_environment(monkeypatch):
    monkeypatch.setenv("BUILD_NUMBER", "34")
    with TestClient(create_app()) as client:
        assert client.get("/health").json()["build"] == "34"


def test_build_is_dev_when_unset(monkeypatch):
    monkeypatch.delenv("BUILD_NUMBER", raising=False)
    with TestClient(create_app()) as client:
        assert client.get("/health").json()["build"] == "dev"


def test_a_decision_follows_the_response_schema(client, level):
    response = client.post("/decide", json=request_body(level))
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "move",
        "mode",
        "predicted_exit",
        "exit_confidence",
        "intercept_cell",
        "model_version",
        "memory",
    }
    assert body["model_version"] == "rule-based"
    assert body["mode"] == "patrol"  # nothing seen or heard yet
    assert body["predicted_exit"] is None
    assert body["exit_confidence"] is None and body["intercept_cell"] is None


def test_a_sighting_starts_a_chase_and_a_prediction(client, level):
    here = request_body(level)["minotaur"]
    player = next(
        [x, here[1]] for x in range(here[0] + 1, level.maze.width) if level.maze.is_walkable((x, here[1]))
    )
    body = client.post("/decide", json=request_body(level, sighting=player)).json()
    assert body["mode"] == "chase"
    assert body["predicted_exit"] in (0, 1, 2)


def test_memory_round_trips_between_decisions(client, level):
    first = client.post("/decide", json=request_body(level, noise=[1, 1])).json()
    second = client.post("/decide", json=request_body(level, tick=2, memory=first["memory"])).json()
    assert second["mode"] == "hunt"  # remembered the noise, without being told again


@pytest.mark.parametrize("forbidden", ["active_exit", "player", "exits"])
def test_an_unlisted_field_is_rejected(client, level, forbidden):
    """FR-G-04: the request cannot carry the active exit or the unseen player."""
    response = client.post("/decide", json={**request_body(level), forbidden: 0})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "overrides",
    [
        {"tick": 0},
        {"tick": "3"},
        {"minotaur": [0, 0]},  # a wall
        {"minotaur": list(load_level().maze.exits[0].cell)},  # an exit, inside a safe zone
        {"sighting": [0, 0]},
        {"source": "human"},  # human games have no bot style
    ],
)
def test_invalid_requests_are_rejected(client, level, overrides):
    assert client.post("/decide", json=request_body(level, **overrides)).status_code == 422


def test_invalid_json_is_rejected(client):
    response = client.post("/decide", content=b"{not json", headers={"content-type": "application/json"})
    assert response.status_code == 422


def test_a_different_configuration_is_refused_with_409(client, level, stream):
    response = client.post("/decide", json=request_body(level, config_hash="0" * 16))
    assert response.status_code == 409
    assert response.json()["config_hash"] == HASH
    assert events_of(stream, "minotaur_decision") == []  # no decision was made


def test_logging_only_fields_never_change_the_decision(client, level):
    base = request_body(level, tick=7, noise=[1, 1])
    a = client.post("/decide", json=base).json()
    b = client.post("/decide", json={**base, "game_id": "other", "source": "human", "bot_style": None}).json()
    c = client.post("/decide", json={**base, "bot_style": "random_walker"}).json()
    assert a == b == c


def test_each_decision_is_logged_as_a_game_event(client, level, stream):
    client.post("/decide", json=request_body(level, game_id="g42", tick=3))
    (event,) = events_of(stream, "minotaur_decision")
    assert event["game_id"] == "g42"
    assert event["source"] == "bot" and event["bot_style"] == "exit_rusher"
    assert event["service"] == "minotaur" and event["build"] == "12"
    assert event["model_version"] == "rule-based"
    assert event["mode"] == "patrol"
    assert event["predicted_exit"] is None
    assert event["exit_confidence"] is None and event["intercept_cell"] is None
    assert event["latency_ms"] >= 0 and event["pod"]


def test_requests_are_logged_but_health_probes_are_not(client, level, stream):
    client.get("/health")
    client.post("/decide", json=request_body(level))
    requests = events_of(stream, "http_request")
    assert [(r["method"], r["path"], r["status"]) for r in requests] == [("POST", "/decide", 200)]
    assert "game_id" not in requests[0]
