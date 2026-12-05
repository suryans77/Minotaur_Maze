"""In-process stand-ins for the minotaur service.

``PolicyDecider`` answers exactly as the real service does (same policy, same
strict response schema), without a network. The others produce one failure
each, for the FR-M-22 fallback tests. The real HTTP path is exercised by the
bot integration test against the real services.
"""

from __future__ import annotations

import asyncio

from mazecore.decision_api import DecisionRequest, DecisionResponse
from mazecore.maze import Level
from mazecore.policy import MODEL_VERSION, Observation, RuleBasedPolicy
from mazecore.settings import RuleSettings

from app.session import CONFIG_MISMATCH, DEADLINE, ERROR, DecisionOutcome


def _cell(value):
    return None if value is None else (value[0], value[1])


class PolicyDecider:
    def __init__(self, level: Level, rules: RuleSettings, model_version: str = MODEL_VERSION) -> None:
        self.policy = RuleBasedPolicy(level, rules)
        self.model_label = MODEL_VERSION
        self.reported_version = model_version
        self.requests: list[dict] = []

    async def decide(self, body: dict) -> DecisionOutcome:
        self.requests.append(body)
        req = DecisionRequest.model_validate(body)  # the game must only ever send valid requests
        decision = self.policy.decide(
            Observation(
                tick=req.tick,
                minotaur=_cell(req.minotaur),
                idle_ticks=req.idle_ticks,
                sighting=_cell(req.sighting),
                noise=_cell(req.noise),
                memory=req.memory,
            )
        )
        response = DecisionResponse(
            move=None if decision.move is None else decision.move.name.lower(),
            mode=decision.mode,
            predicted_exit=decision.predicted_exit,
            exit_confidence=None,
            intercept_cell=None,
            model_version=self.reported_version,
            memory=decision.memory,
        )
        self.model_label = response.model_version
        return DecisionOutcome(response, None, 1.0)

    async def refresh_label(self) -> None:
        pass

    async def aclose(self) -> None:
        pass


class FailingDecider:
    """Every decision fails the same way."""

    def __init__(self, failure: str = ERROR, delay: float = 0.0) -> None:
        assert failure in (DEADLINE, ERROR, CONFIG_MISMATCH)
        self.failure = failure
        self.delay = delay
        self.model_label = MODEL_VERSION

    async def decide(self, body: dict) -> DecisionOutcome:
        if self.delay:
            await asyncio.sleep(self.delay)
        return DecisionOutcome(None, self.failure, 50.0)

    async def refresh_label(self) -> None:
        pass

    async def aclose(self) -> None:
        pass


class ExplodingDecider(FailingDecider):
    """``decide`` raises: the runtime must still treat it as an ``error`` fallback."""

    async def decide(self, body: dict) -> DecisionOutcome:
        raise RuntimeError("boom")
