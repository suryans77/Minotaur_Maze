"""The JSON event envelope (SRS 8.1, Appendix B), and that the committed
Logstash pipeline would accept it."""

from __future__ import annotations

import io
import json
import re
import threading
from datetime import datetime

import pytest

from mazecore.buildinfo import BuildInfo
from mazecore.eventlog import BASE_FIELDS, COMMON_FIELDS, EventLog, utc_timestamp

INFO = BuildInfo(build="7", commit="abc", model_version="none")
FIXED_TS = "2026-11-30T12:00:00.123Z"


@pytest.fixture
def out() -> io.StringIO:
    return io.StringIO()


@pytest.fixture
def log(out) -> EventLog:
    return EventLog("game", INFO, out, clock=lambda: FIXED_TS)


def lines(out: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_game_event_has_all_common_fields_first_then_extras(log, out):
    log.emit("game_start", game_id="g1", source="human", active_exit=2, start_cell=[3, 5])
    (event,) = lines(out)
    assert list(event)[: len(COMMON_FIELDS)] == list(COMMON_FIELDS)
    assert event == {
        "ts": FIXED_TS,
        "event": "game_start",
        "service": "game",
        "build": "7",
        "model_version": "none",
        "game_id": "g1",
        "source": "human",
        "bot_style": None,
        "active_exit": 2,
        "start_cell": [3, 5],
    }


def test_bot_game_event_carries_bot_style(log, out):
    log.emit("step", game_id="g2", source="bot", bot_style="exit-rusher", tick=1)
    (event,) = lines(out)
    assert (event["source"], event["bot_style"]) == ("bot", "exit-rusher")


def test_event_outside_a_game_has_no_game_fields(log, out):
    log.http_request("GET", "/", 200, 1.23456)
    (event,) = lines(out)
    assert event == {
        "ts": FIXED_TS,
        "event": "http_request",
        "service": "game",
        "build": "7",
        "model_version": "none",
        "method": "GET",
        "path": "/",
        "status": 200,
        "latency_ms": 1.23,
    }
    assert list(event)[: len(BASE_FIELDS)] == list(BASE_FIELDS)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"source": "human"},  # game fields without a game
        {"bot_style": "random-walker"},
        {"game_id": "g"},  # game event without a source
        {"game_id": "g", "source": "robot"},
        {"game_id": "g", "source": "bot"},  # bot without bot_style
        {"game_id": "g", "source": "human", "bot_style": "x"},  # human with bot_style
    ],
)
def test_game_fields_are_validated(log, kwargs):
    with pytest.raises(ValueError):
        log.emit("step", **kwargs)


def test_emit_returns_what_it_wrote(log, out):
    assert log.emit("step", tick=1) == lines(out)[0]


def test_each_event_is_exactly_one_line_starting_with_a_brace(log, out):
    """Logstash drops anything that is not one JSON object per line."""
    log.emit("error", message="multi\nline\nmessage")
    log.emit("step", tick=2)
    raw = out.getvalue().splitlines()
    assert len(raw) == 2
    assert all(line.startswith("{") for line in raw)


def test_error_event_carries_message_and_stack(log, out):
    try:
        raise ValueError("bad")
    except ValueError as exc:
        log.error("something failed", exc)
    log.error("no exception")
    with_stack, without = lines(out)
    assert with_stack["event"] == "error"
    assert with_stack["message"] == "something failed"
    assert "ValueError: bad" in with_stack["stack"]
    assert without["stack"] is None


@pytest.mark.parametrize("field", ["ts", "event", "service", "build", "model_version"])
def test_fixed_common_fields_cannot_be_overridden(log, field):
    with pytest.raises((ValueError, TypeError)):
        log.emit("step", **{field: "x"})


def test_event_type_is_required(log):
    with pytest.raises(ValueError):
        log.emit("")


def test_default_timestamp_is_iso8601_utc_with_milliseconds():
    ts = utc_timestamp()
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", ts)
    assert datetime.fromisoformat(ts.replace("Z", "+00:00")).utcoffset().total_seconds() == 0


def test_writes_to_current_stdout_when_no_stream_given(capsys):
    EventLog("game", INFO).emit("step", tick=3)
    assert json.loads(capsys.readouterr().out)["tick"] == 3


def test_concurrent_writes_never_interleave(log, out):
    def worker(n: int) -> None:
        for i in range(200):
            log.emit("step", worker=n, tick=i, padding="x" * 200)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(lines(out)) == 8 * 200  # every line parses
