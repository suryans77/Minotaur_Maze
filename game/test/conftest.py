from __future__ import annotations

import io
import json

import pytest
from fakes import PolicyDecider
from fastapi.testclient import TestClient
from mazecore.buildinfo import BuildInfo
from mazecore.eventlog import EventLog
from mazecore.maze import Level, load_level
from mazecore.settings import RuleSettings, load_rule_settings
from mazecore.testing import TOY_GRID, TOY_RULES, make_toy_level  # noqa: F401  (re-exported for tests)

from app.main import create_app

FAST_TICK = 0.002  # seconds per tick in WebSocket tests, instead of 0.1


@pytest.fixture(scope="session")
def toy_level() -> Level:
    return make_toy_level()


@pytest.fixture(scope="session")
def level() -> Level:
    """The committed maze and settings, loaded with full validation."""
    return load_level()


@pytest.fixture(scope="session")
def rules() -> RuleSettings:
    return load_rule_settings()


class EventStream(io.StringIO):
    """A captured event log, readable as parsed events."""

    def events(self, kind: str | None = None) -> list[dict]:
        records = [json.loads(line) for line in self.getvalue().splitlines()]
        return [r for r in records if kind is None or r["event"] == kind]


@pytest.fixture
def stream() -> EventStream:
    return EventStream()


def make_app(level, rules, stream, decider=None, **kwargs):
    info = BuildInfo(build="77", commit="abc123", model_version="none")
    decider = PolicyDecider(level, rules) if decider is None else decider
    events = EventLog("game", info, stream=stream, model_version=lambda: decider.model_label)
    kwargs.setdefault("tick_interval", FAST_TICK)
    return create_app(info, events, decider=decider, level=level, rules=rules, **kwargs)


@pytest.fixture
def client(level, rules, stream):
    with TestClient(make_app(level, rules, stream)) as test_client:  # runs startup and shutdown
        yield test_client
