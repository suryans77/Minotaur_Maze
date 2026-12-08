"""The minotaur service with a model baked in (FR-M-01 to FR-M-05, FR-D-17)."""

from __future__ import annotations

import io
import json

import pytest
from fastapi.testclient import TestClient
from features.predictor import METADATA_FILE, ModelLoadError
from features.testing import write_tiny_model
from mazecore.buildinfo import BuildInfo
from mazecore.confighash import config_hash
from mazecore.eventlog import EventLog
from mazecore.maze import load_level
from mazecore.settings import load_rule_settings

from app.main import create_app

HASH = config_hash()


@pytest.fixture(scope="module")
def level():
    return load_level()


@pytest.fixture(scope="module")
def rules():
    return load_rule_settings()


@pytest.fixture(scope="module")
def model_dir(level, rules, tmp_path_factory):
    return write_tiny_model(level, rules, tmp_path_factory.mktemp("model"), model_version="model-31")


@pytest.fixture
def stream() -> io.StringIO:
    return io.StringIO()


def make_client(stream, **kwargs):
    info = BuildInfo(build="12", commit="abc", model_version="ignored")
    return TestClient(create_app(build="12", events=EventLog("minotaur", info, stream=stream), **kwargs))


def body(level, **overrides) -> dict:
    region = sorted(level.minotaur_graph())
    request = {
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
    request.update(overrides)
    return request


def decisions(stream) -> list[dict]:
    return [r for r in map(json.loads, stream.getvalue().splitlines()) if r["event"] == "minotaur_decision"]


def test_health_reports_the_model_version(stream, model_dir):
    with make_client(stream, model_dir=model_dir) as client:
        assert client.get("/health").json()["model_version"] == "model-31"


def test_model_dir_from_the_environment(monkeypatch, model_dir):
    monkeypatch.setenv("MODEL_DIR", str(model_dir))
    with TestClient(create_app()) as client:
        assert client.get("/health").json()["model_version"] == "model-31"


def test_an_empty_model_dir_serves_the_rule_based_minotaur(stream, tmp_path):
    with make_client(stream, model_dir=tmp_path) as client:
        assert client.get("/health").json()["model_version"] == "rule-based"


def test_every_response_carries_the_model_version_and_prediction(stream, level, model_dir):
    """FR-M-05, and the decision is logged with the model's version."""
    start = level.start_cells[0]
    with make_client(stream, model_dir=model_dir) as client:
        memory = None
        for tick, noise in ((1, None), (2, list(start)), (3, None)):
            response = client.post("/decide", json=body(level, tick=tick, noise=noise, memory=memory))
            assert response.status_code == 200
            data = response.json()
            assert data["model_version"] == "model-31"
            assert data["predicted_exit"] in (0, 1, 2)
            assert 0 <= data["exit_confidence"] <= 1
            memory = data["memory"]
    assert data["mode"] == "hunt" and data["intercept_cell"] is not None  # out of sight, heard recently
    logged = decisions(stream)
    assert [d["model_version"] for d in logged] == ["model-31"] * 3
    assert logged[-1]["intercept_cell"] == data["intercept_cell"]


def test_in_sight_the_service_chases(stream, level, model_dir):
    region = sorted(level.minotaur_graph())
    here = region[len(region) // 2]
    neighbour = next(c for c in region if abs(c[0] - here[0]) + abs(c[1] - here[1]) == 1)
    with make_client(stream, model_dir=model_dir) as client:
        data = client.post("/decide", json=body(level, sighting=list(neighbour))).json()
    assert data["mode"] == "chase" and data["intercept_cell"] is None


def test_a_bad_model_stops_startup(level, rules, tmp_path, stream):
    """FR-D-17: never serve a model that does not load; the pod is never ready."""
    directory = write_tiny_model(level, rules, tmp_path / "m", fingerprint="f" * 16)
    with pytest.raises(ModelLoadError):
        create_app(model_dir=directory)
    (directory / METADATA_FILE).unlink()
    with pytest.raises(ModelLoadError):
        create_app(model_dir=directory)


class ExplodingPredictor:
    model_version = "model-99"

    def __init__(self) -> None:
        self.calls = 0

    def predict(self, track, tick, minotaur):
        self.calls += 1
        if self.calls > 1:  # the start-up warm-up succeeds
            raise RuntimeError("model blew up")
        from mazecore.intercept import ExitPrediction

        return ExitPrediction(0, 0.5)


def test_a_failing_model_decision_is_made_rule_based(stream, level):
    with make_client(stream, predictor=ExplodingPredictor()) as client:
        data = client.post("/decide", json=body(level)).json()
    assert data["model_version"] == "rule-based"
    records = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert any(r["event"] == "error" and "rule-based" in r["message"] for r in records)
    assert decisions(stream)[-1]["model_version"] == "rule-based"
