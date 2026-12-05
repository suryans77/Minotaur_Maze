"""Phase 1 placeholder: build info from the environment, the page, and error events."""

from __future__ import annotations

import io
import json
import re

import pytest
from fakes import FailingDecider
from fastapi.testclient import TestClient
from mazecore.buildinfo import BuildInfo
from mazecore.eventlog import EventLog

from app.main import create_app
from app.placeholder import PLACEHOLDER_TEXT, render_page

INFO = BuildInfo(build="42", commit="abc123def456", model_version="none")


def build_on_page(html: str) -> str:
    match = re.search(r'id="build">([^<]*)<', html)
    assert match, "page has no build element"
    return match.group(1)


# --- BuildInfo -------------------------------------------------------------------


def test_build_info_from_env():
    info = BuildInfo.from_env(
        {"BUILD_NUMBER": "17", "GIT_COMMIT": "0123456789abcdef0123", "MODEL_VERSION": "model-3"}
    )
    assert info == BuildInfo(build="17", commit="0123456789ab", model_version="model-3")


@pytest.mark.parametrize("env", [{}, {"BUILD_NUMBER": "", "GIT_COMMIT": "  ", "MODEL_VERSION": ""}])
def test_build_info_defaults_when_unset_or_blank(env):
    assert BuildInfo.from_env(env) == BuildInfo(build="dev", commit="unknown", model_version="none")


# --- page --------------------------------------------------------------------------


def test_page_shows_text_build_commit_and_model():
    html = render_page(INFO)
    assert PLACEHOLDER_TEXT in html
    assert build_on_page(html) == "42"
    assert 'id="commit">abc123def456<' in html
    assert 'id="model-version">none<' in html


def test_page_escapes_values():
    html = render_page(BuildInfo(build="<b>", commit="x", model_version="y"), text="a & b")
    assert build_on_page(html) == "&lt;b&gt;"
    assert "a &amp; b" in html


def test_index_serves_page_uncached():
    with TestClient(create_app(info=INFO, events=EventLog("game", INFO, io.StringIO()))) as client:
        response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    assert build_on_page(response.text) == "42"


def test_app_reads_build_number_from_environment(monkeypatch):
    monkeypatch.setenv("BUILD_NUMBER", "99")
    with TestClient(create_app()) as client:
        assert build_on_page(client.get("/").text) == "99"


# --- error events --------------------------------------------------------------------


def test_unhandled_request_error_is_logged_as_error_event():
    out = io.StringIO()
    # A reachable minotaur service, so startup logs no error of its own (test_decider.py).
    app = create_app(info=INFO, events=EventLog("game", INFO, out), decider=FailingDecider())

    @app.get("/boom")
    async def boom():
        raise RuntimeError("kaboom")

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/boom").status_code == 500

    error, request = [json.loads(line) for line in out.getvalue().splitlines()]
    assert error["event"] == "error"
    assert error["service"] == "game"
    assert error["build"] == "42"
    assert error["message"] == "unhandled exception on GET /boom"
    assert "RuntimeError: kaboom" in error["stack"]
    assert (request["event"], request["path"], request["status"]) == ("http_request", "/boom", 500)


def logged_requests(out: io.StringIO) -> list[dict]:
    return [e for e in map(json.loads, out.getvalue().splitlines()) if e["event"] == "http_request"]


def test_requests_are_logged_except_health_probes():
    out = io.StringIO()
    with TestClient(create_app(info=INFO, events=EventLog("game", INFO, out))) as client:
        client.get("/")
        client.get("/health")
        client.get("/missing")
    requests = logged_requests(out)
    assert [(r["method"], r["path"], r["status"]) for r in requests] == [
        ("GET", "/", 200),
        ("GET", "/missing", 404),
    ]
    for r in requests:
        assert r["service"] == "game" and r["build"] == "42"
        assert isinstance(r["latency_ms"], float) and r["latency_ms"] >= 0
        assert not {"game_id", "source", "bot_style", "pod"} & set(r)


def test_websocket_traffic_writes_no_request_events():
    out = io.StringIO()
    with TestClient(create_app(info=INFO, events=EventLog("game", INFO, out))) as client:
        with client.websocket_connect("/ws") as ws:
            ws.send_text("hi")
    assert logged_requests(out) == []
