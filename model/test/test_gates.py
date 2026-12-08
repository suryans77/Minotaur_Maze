"""Gate verdicts carry measured values and reasons (FR-M-10, FR-M-11, FR-M-12, FR-M-18)."""

from __future__ import annotations

from features.replay import CHECKPOINTS

from trainer.gates import baseline_check, blocking_failures, fun_gate, latency_gate, quality_gate


def table(accuracy_at: dict[int, float], n: int = 100) -> dict:
    return {
        pct: {
            "correct": round(accuracy_at.get(pct, 0.5) * n),
            "n": n,
            "accuracy": accuracy_at.get(pct, 0.5),
            "ci95": None,
        }
        for pct in CHECKPOINTS
    }


def test_quality_passes_when_at_least_production_and_above_baseline():
    tables = {"candidate": table({50: 0.42}), "production": table({50: 0.42}), "baseline": table({50: 0.08})}
    gate = quality_gate(tables, 50, "model-3")
    assert gate.passed and gate.measured["candidate"] == 0.42 and gate.measured["production_version"] == "model-3"


def test_quality_fails_below_production_with_the_numbers():
    tables = {"candidate": table({50: 0.40}), "production": table({50: 0.45}), "baseline": table({50: 0.08})}
    gate = quality_gate(tables, 50, "model-3")
    assert not gate.passed and gate.blocking
    assert "40.0%" in gate.reasons[0] and "45.0%" in gate.reasons[0] and "model-3" in gate.reasons[0]


def test_quality_fails_when_not_beating_the_baseline():
    tables = {"candidate": table({50: 0.30}), "production": table({50: 0.30}), "baseline": table({50: 0.30})}
    gate = quality_gate(tables, 50, "rule-based")
    assert not gate.passed and "baseline" in gate.reasons[0]


def test_baseline_check_is_reported_but_not_blocking():
    tables = {"candidate": table({10: 0.30}), "baseline": table({50: 0.1})}
    gate = baseline_check(tables, 50)
    assert not gate.passed and not gate.blocking and "33.3%" in gate.reasons[0]
    assert gate.measured["checkpoints_above_floor"] == 9
    assert not blocking_failures([gate])


def summary(caught: int, finished: int, errors: int = 0) -> dict:
    return {
        "catch_rate": round(caught / finished, 4) if finished else None,
        "caught": caught,
        "finished": finished,
        "escaped": finished - caught,
        "timeout": 0,
        "fallbacks": 0,
        "errors": errors,
        "styles": {},
    }


def test_fun_gate_band_and_game_count():
    assert fun_gate(summary(30, 60), 0.4, 0.6).passed
    low = fun_gate(summary(7, 60), 0.4, 0.6)
    assert not low.passed and "11.7%" in low.reasons[0] and "too easy" in low.reasons[0]
    high = fun_gate(summary(50, 60), 0.4, 0.6)
    assert not high.passed and "unwinnable" in high.reasons[0]
    few = fun_gate(summary(25, 50), 0.4, 0.6)
    assert not few.passed and "more than 50" in few.reasons[0]  # FR-M-11: over 50 games
    assert not fun_gate(summary(30, 60, errors=2), 0.4, 0.6).passed


def test_latency_gate():
    fast = latency_gate([1.0] * 95 + [30.0] * 5, 20.0, how="test")
    assert fast.passed and fast.measured["p95_ms"] == 1.0
    slow = latency_gate([1.0] * 94 + [30.0] * 6, 20.0, how="test")
    assert not slow.passed and "30.0 ms" in slow.reasons[0]
    assert not latency_gate([1.0] * 100, 20.0, how="test", failures=1).passed
    assert not latency_gate([], 20.0, how="test").passed
