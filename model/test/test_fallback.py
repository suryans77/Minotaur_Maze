"""FR-M-22 with the ML Minotaur: the game keeps playing whatever the service does.

Real game session, rules and bots (``trainer.harness``); the ML Minotaur is
served in-process, and the service failures the game server's client maps to
fallback reasons (game/app/decider.py: no answer within 50 ms -> deadline,
connection refused or a 5xx -> error) are injected at chosen ticks. The
session must fall back to its own rule-based policy for exactly those ticks,
log a fallback event with the reason, finish the game normally, and the ML
Minotaur must pick up again afterwards with its memory intact.
"""

from __future__ import annotations

import math

import pytest
from features.predictor import LightGBMExitPredictor
from features.testing import write_tiny_model
from mazecore.intercept import EXTENSION_KEY, InterceptPolicy
from mazecore.policy import RuleBasedPolicy

from app.session import DEADLINE, ERROR, DecisionOutcome
from trainer.harness import FINISHED, InProcessDecider, play_game


@pytest.fixture(scope="module")
def ml_policy(level, rules, tmp_path_factory):
    directory = write_tiny_model(level, rules, tmp_path_factory.mktemp("m"), model_version="model-77")
    return InterceptPolicy(level, rules, LightGBMExitPredictor.load(directory, level, rules))


class FlakyService(InProcessDecider):
    """The ML service, failing with ``failure`` on the ticks ``broken(tick)`` says."""

    def __init__(self, policy, broken, failure: str) -> None:
        super().__init__(policy)
        self.broken, self.failure = broken, failure
        self.served: list[dict] = []  # memories the service answered with, by tick

    def decide(self, body: dict) -> DecisionOutcome:
        if self.broken(body["tick"]):
            return DecisionOutcome(None, self.failure, 50.0 if self.failure == DEADLINE else 1.0)
        outcome = super().decide(body)
        self.served.append({"tick": body["tick"], "memory": outcome.response.memory, "request": body})
        return outcome


def events_of(level, rules, decider, style="exit_rusher", seed=31):
    events: list[dict] = []
    game = play_game(level, rules, decider, style, seed, events_out=events)
    return game, events


def fallback_ticks(events: list[dict]) -> list[int]:
    """The tick of each fallback: it is logged before that tick's step event."""
    ticks, steps = [], 0
    for e in events:
        if e["event"] == "step":
            steps += 1
        elif e["event"] == "fallback":
            ticks.append(steps + 1)
    return ticks


def outcome_tick(pct: int, total: int) -> int:
    return math.ceil(pct * total / 100)


def test_service_stopped_mid_game(level, rules, ml_policy):
    """The minotaur service is killed at tick 6 and never comes back: every
    later decision is the rule-based fallback, and the game ends normally."""
    decider = FlakyService(ml_policy, lambda tick: tick >= 6, ERROR)
    game, events = events_of(level, rules, decider)
    fallbacks = [e for e in events if e["event"] == "fallback"]
    assert game.result in FINISHED and game.ticks >= 6
    assert len(fallbacks) == game.ticks - 5 and {f["reason"] for f in fallbacks} == {ERROR}
    assert not [e for e in events if e["event"] == "error"]
    outcomes = [e for e in events if e["event"] == "prediction_outcome"]
    assert len(outcomes) == 10  # live accuracy still gets its ten checkpoints
    assert fallback_ticks(events) == list(range(6, game.ticks + 1))
    late = [o for o in outcomes if outcome_tick(o["game_time_pct"], game.ticks) >= 6]
    assert late and all(o["from_fallback"] and o["model_version"] == "rule-based" for o in late)
    early = [o for o in outcomes if outcome_tick(o["game_time_pct"], game.ticks) < 6]
    assert all(not o["from_fallback"] and o["model_version"] == "model-77" for o in early)


@pytest.mark.parametrize("failure", [DEADLINE, ERROR])
def test_intermittent_failures_fall_back_tick_by_tick(level, rules, ml_policy, failure):
    decider = FlakyService(ml_policy, lambda tick: tick % 3 == 0, failure)
    game, events = events_of(level, rules, decider, style="backtracker", seed=44)
    fallbacks = [e for e in events if e["event"] == "fallback"]
    assert game.result in FINISHED
    assert fallback_ticks(events) == [t for t in range(1, game.ticks + 1) if t % 3 == 0]
    assert {f["reason"] for f in fallbacks} == {failure}
    # After every fallback the ML Minotaur answers again, with its track carried
    # through the rule-based decision's memory (mazecore.policy passes "ml" on).
    after = [s for s in decider.served if s["tick"] % 3 == 1 and s["tick"] > 1]
    assert after
    for served in after:
        assert served["request"]["memory"] is not None and EXTENSION_KEY in served["request"]["memory"]
        assert served["memory"][EXTENSION_KEY]["v"] == 1


def test_the_fallback_is_the_rule_based_decision(level, rules, ml_policy):
    """With every decision failing, the game is exactly the rule-based game."""
    always = FlakyService(ml_policy, lambda tick: True, ERROR)
    failed, _ = events_of(level, rules, always, seed=52)
    rule_based, _ = events_of(level, rules, InProcessDecider(RuleBasedPolicy(level, rules)), seed=52)
    assert (failed.result, failed.ticks, failed.catch_cell) == (
        rule_based.result,
        rule_based.ticks,
        rule_based.catch_cell,
    )
    assert failed.fallbacks == failed.ticks
