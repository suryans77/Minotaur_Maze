"""The minotaur client maps every failure to a fallback reason (SRS Appendix D, FR-M-22).

Isolated failure paths use httpx2's mock transport; the real HTTP path is
covered by the bot integration test against the real services.
"""

from __future__ import annotations

import asyncio
import json

import httpx2
import pytest
from conftest import EventStream, make_app
from fakes import FailingDecider
from fastapi.testclient import TestClient

from app.decider import MinotaurClient

GOOD = {
    "move": "up",
    "mode": "patrol",
    "predicted_exit": None,
    "exit_confidence": None,
    "intercept_cell": None,
    "model_version": "model-12",
    "memory": {"v": 1},
}


def client_for(handler, deadline=0.05) -> MinotaurClient:
    transport = httpx2.MockTransport(handler)
    return MinotaurClient(
        "http://minotaur", deadline, httpx2.AsyncClient(base_url="http://minotaur", transport=transport)
    )


def decide(client: MinotaurClient):
    return asyncio.run(client.decide({"tick": 1}))


def test_a_valid_response_is_used_and_updates_the_model_label():
    client = client_for(lambda request: httpx2.Response(200, json=GOOD))
    outcome = decide(client)
    assert outcome.failure is None and outcome.response.move == "up"
    assert client.model_label == "model-12"


@pytest.mark.parametrize(
    ("response", "failure"),
    [
        (httpx2.Response(409, json={"detail": "config_hash mismatch"}), "config_mismatch"),
        (httpx2.Response(422, json={"detail": []}), "error"),
        (httpx2.Response(500, text="boom"), "error"),
        (httpx2.Response(200, text="not json"), "error"),
        (httpx2.Response(200, json={**GOOD, "active_exit": 1}), "error"),  # schema break
        (httpx2.Response(200, json={**GOOD, "move": "north"}), "error"),
        (httpx2.Response(200, json={**GOOD, "memory": {"pad": "x" * 5000}}), "error"),  # > 4 KB
    ],
)
def test_failures_map_to_fallback_reasons(response, failure):
    client = client_for(lambda request: response)
    outcome = decide(client)
    assert outcome.response is None and outcome.failure == failure
    assert client.model_label == "rule-based"


def test_a_connection_error_is_an_error():
    def refuse(request):
        raise httpx2.ConnectError("refused")

    assert decide(client_for(refuse)).failure == "error"


def test_no_answer_within_the_deadline_is_a_deadline():
    async def slow(request):
        await asyncio.sleep(0.2)
        return httpx2.Response(200, json=GOOD)

    outcome = decide(client_for(slow, deadline=0.05))
    assert outcome.failure == "deadline"
    assert 45 <= outcome.latency_ms < 150


def test_the_request_body_is_sent_as_json():
    seen = {}

    def handler(request):
        seen.update(path=request.url.path, body=json.loads(request.content))
        return httpx2.Response(200, json=GOOD)

    asyncio.run(client_for(handler).decide({"tick": 7, "memory": None}))
    assert seen == {"path": "/decide", "body": {"tick": 7, "memory": None}}


def test_the_label_comes_from_health():
    health = {
        "status": "ok",
        "service": "minotaur",
        "build": "3",
        "model_version": "model-3",
        "config_hash": "0" * 16,
    }
    client = client_for(lambda request: httpx2.Response(200, json=health))
    assert asyncio.run(client.refresh_label()) is None
    assert client.model_label == "model-3"
    down = client_for(lambda request: httpx2.Response(503, text="no"))
    assert asyncio.run(down.refresh_label()) is not None
    assert down.model_label == "rule-based"


def test_an_unreachable_minotaur_at_startup_is_an_error_event(level, rules):
    class Down(FailingDecider):
        async def refresh_label(self):
            return "ConnectError: refused"

    stream = EventStream()
    with TestClient(make_app(level, rules, stream, decider=Down())) as client:
        client.get("/health")  # startup has run
        for _ in range(100):
            if stream.events("error"):
                break
            asyncio.run(asyncio.sleep(0.01))
    (error,) = stream.events("error")
    assert "unreachable" in error["message"] and "game_id" not in error
