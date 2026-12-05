"""The game server's client for the minotaur decision API (SRS Appendix D, FR-M-22).

``MinotaurClient.decide`` never raises: it returns a ``DecisionOutcome`` with
either a response that passed the strict Appendix D schema, or the reason
there is none, which the session turns into a fallback:

==========================================  ===================
What happened                               ``failure``
==========================================  ===================
no complete response within 50 ms           ``deadline``
HTTP 409: the service's config differs      ``config_mismatch``
connection error, any other non-2xx,        ``error``
invalid JSON, schema break, memory > 4 KB
==========================================  ===================

It also tracks the model label (Appendix E, "Version labels"): the model
version the game server last received from the service, from ``/health`` at
startup and then from each decision; ``rule-based`` until the service has
answered.
"""

from __future__ import annotations

import asyncio
import time
from typing import Protocol

import httpx2
from mazecore.decision_api import DEADLINE_SECONDS, DecisionResponse, Health
from mazecore.policy import MODEL_VERSION
from pydantic import ValidationError

from app.session import CONFIG_MISMATCH, DEADLINE, ERROR, DecisionOutcome


class Decider(Protocol):
    model_label: str

    async def decide(self, body: dict) -> DecisionOutcome: ...

    async def refresh_label(self) -> str | None: ...

    async def aclose(self) -> None: ...


class MinotaurClient:
    """Calls the minotaur service through its Kubernetes Service (load balancer 2)."""

    def __init__(
        self, base_url: str, deadline: float = DEADLINE_SECONDS, client: httpx2.AsyncClient | None = None
    ) -> None:
        self.deadline = deadline
        self.model_label = MODEL_VERSION
        self._client = client if client is not None else httpx2.AsyncClient(base_url=base_url, timeout=2.0)

    async def decide(self, body: dict) -> DecisionOutcome:
        start = time.perf_counter()

        def waited() -> float:
            return (time.perf_counter() - start) * 1000

        try:
            response = await asyncio.wait_for(self._client.post("/decide", json=body), self.deadline)
        except TimeoutError:
            return DecisionOutcome(None, DEADLINE, waited())
        except Exception:  # connection refused, reset, DNS failure ...
            return DecisionOutcome(None, ERROR, waited())
        if response.status_code == 409:
            return DecisionOutcome(None, CONFIG_MISMATCH, waited())
        if response.status_code != 200:
            return DecisionOutcome(None, ERROR, waited())
        try:
            decision = DecisionResponse.model_validate_json(response.content)
        except ValidationError:
            return DecisionOutcome(None, ERROR, waited())
        self.model_label = decision.model_version
        return DecisionOutcome(decision, None, waited())

    async def refresh_label(self) -> str | None:
        """Read the model version from ``/health``. Returns ``None`` on success,
        or what went wrong (the label is then kept)."""
        try:
            response = await self._client.get("/health", timeout=2.0)
            self.model_label = Health.model_validate_json(response.content).model_version
        except Exception as exc:
            return f"{type(exc).__name__}: {exc}"
        return None

    async def aclose(self) -> None:
        await self._client.aclose()
