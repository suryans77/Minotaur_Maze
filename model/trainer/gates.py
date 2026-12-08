"""The model gates (FR-M-10 to FR-M-12) and the FR-M-18 baseline check.

Each gate returns a ``GateResult``: pass or fail, the measured values, the
threshold they were held to and, when it fails, the reason in words. The
pipeline prints them and stops before any image is published if one fails
(SRS 6.3); ``model_trained`` carries them to Elasticsearch (Appendix B).

* **Quality** (FR-M-10): accuracy at 50 % of game time on the held-out games
  is at least the production model's, on the same games, **and** above the
  "nearest exit" baseline's. Prediction accuracy only, never a catch rate.
* **Fun** (FR-M-11): over more than 50 simulated games against the
  purposeful bots, the candidate Minotaur's catch rate is in 40-60 %.
* **Latency** (FR-M-12): p95 decision time under load is under 20 ms.

``baseline_check`` (FR-M-18) is reported with the gates but does not block a
build: it is an acceptance requirement of the predictor (SRS 4.4), measured
over the same games, and "beats 33 % throughout" at early checkpoints is
dominated by sampling noise on ~100 test games. It is never hidden: its
measured values are in the metadata, the event and the Phase 4 report.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from trainer.evaluate import RANDOM_FLOOR
from trainer.harness import percentile


@dataclass
class GateResult:
    name: str
    passed: bool
    measured: dict[str, Any]
    threshold: dict[str, Any]
    reasons: list[str] = field(default_factory=list)
    blocking: bool = True

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def line(self) -> str:
        verdict = "PASS" if self.passed else ("FAIL" if self.blocking else "FAIL (non-blocking)")
        text = f"{self.name:<9} {verdict:<20} {_short(self.measured)}"
        return text + "".join(f"\n{'':<9} reason: {r}" for r in self.reasons)


def _short(measured: Mapping[str, Any]) -> str:
    return ", ".join(f"{k}={v}" for k, v in measured.items() if not isinstance(v, dict | list))


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{100 * value:.1f}%"


def quality_gate(
    tables: Mapping[str, Mapping[int, Mapping[str, Any]]], checkpoint: int, production_version: str
) -> GateResult:
    """FR-M-10 from ``checkpoint_accuracy`` tables named candidate, production and baseline."""
    cand, prod, base = (tables[name][checkpoint] for name in ("candidate", "production", "baseline"))
    measured = {
        "checkpoint_pct": checkpoint,
        "games": cand["n"],
        "candidate": cand["accuracy"],
        "candidate_correct": cand["correct"],
        "candidate_ci95": cand["ci95"],
        "production": prod["accuracy"],
        "production_version": production_version,
        "baseline": base["accuracy"],
    }
    reasons = []
    if not cand["n"]:
        reasons.append("no held-out games to score")
    else:
        if cand["accuracy"] < prod["accuracy"]:
            reasons.append(
                f"candidate accuracy {_pct(cand['accuracy'])} at {checkpoint}% of game time is below "
                f"production ({production_version}) {_pct(prod['accuracy'])} on the same {cand['n']} games"
            )
        if not cand["accuracy"] > base["accuracy"]:
            reasons.append(
                f"candidate accuracy {_pct(cand['accuracy'])} does not beat the nearest-exit baseline "
                f"{_pct(base['accuracy'])} at {checkpoint}% of game time"
            )
    return GateResult(
        name="quality",
        passed=not reasons,
        measured=measured,
        threshold={"vs_production": ">=", "vs_baseline": ">", "checkpoint_pct": checkpoint},
        reasons=reasons,
    )


def baseline_check(tables: Mapping[str, Mapping[int, Mapping[str, Any]]], checkpoint: int) -> GateResult:
    """FR-M-18: beats nearest exit at ``checkpoint`` and the 33 % floor at every checkpoint."""
    cand, base = tables["candidate"], tables["baseline"]
    below = [pct for pct, row in cand.items() if row["accuracy"] is None or not row["accuracy"] > RANDOM_FLOOR]
    reasons = [
        f"at {pct}% of game time accuracy {_pct(cand[pct]['accuracy'])} "
        f"(n={cand[pct]['n']}, 95% CI {cand[pct]['ci95']}) is not above the 33.3% floor"
        for pct in below
    ]
    if not (cand[checkpoint]["accuracy"] or 0) > (base[checkpoint]["accuracy"] or 0):
        reasons.append(f"does not beat nearest exit at {checkpoint}% of game time")
    return GateResult(
        name="baseline",
        passed=not reasons,
        measured={
            "by_checkpoint": {pct: row["accuracy"] for pct, row in cand.items()},
            "baseline_by_checkpoint": {pct: row["accuracy"] for pct, row in base.items()},
            "checkpoints_above_floor": len(cand) - len(below),
            "checkpoints": len(cand),
        },
        threshold={"floor": round(RANDOM_FLOOR, 4), "vs_baseline_at": checkpoint},
        reasons=reasons,
        blocking=False,
    )


def fun_gate(summary: Mapping[str, Any], low: float, high: float, *, more_than: int = 50) -> GateResult:
    """FR-M-11 from ``harness.catch_summary`` of the candidate's games."""
    rate, finished = summary["catch_rate"], summary["finished"]
    reasons = []
    if finished <= more_than:
        reasons.append(f"only {finished} finished games; the fun gate needs more than {more_than}")
    if rate is None:
        reasons.append("no finished games, so no catch rate")
    elif not low <= rate <= high:
        side = "unwinnable: the Minotaur catches too often" if rate > high else "too easy: the player escapes"
        reasons.append(f"catch rate {_pct(rate)} is outside {_pct(low)}-{_pct(high)} ({side})")
    if summary.get("errors"):
        reasons.append(f"{summary['errors']} error events during the simulated games")
    return GateResult(
        name="fun",
        passed=not reasons,
        measured={
            "catch_rate": rate,
            "caught": summary["caught"],
            "finished": finished,
            "escaped": summary["escaped"],
            "timeout": summary["timeout"],
            "fallbacks": summary["fallbacks"],
            "by_style": {s: b["catch_rate"] for s, b in summary["styles"].items()},
        },
        threshold={"min_catch_rate": low, "max_catch_rate": high, "more_than_games": more_than},
        reasons=reasons,
    )


def latency_gate(latencies_ms: Sequence[float], p95_limit_ms: float, *, how: str, failures: int = 0) -> GateResult:
    """FR-M-12: p95 decision time under ``p95_limit_ms`` (strictly)."""
    p95 = percentile(latencies_ms, 95)
    reasons = []
    if p95 is None:
        reasons.append("no decisions were timed")
    elif not p95 < p95_limit_ms:
        reasons.append(f"p95 decision time {p95} ms is not under {p95_limit_ms} ms")
    if failures:
        reasons.append(f"{failures} requests failed during the load test")
    return GateResult(
        name="latency",
        passed=not reasons,
        measured={
            "p95_ms": p95,
            "p50_ms": percentile(latencies_ms, 50),
            "p99_ms": percentile(latencies_ms, 99),
            "max_ms": round(max(latencies_ms), 3) if latencies_ms else None,
            "requests": len(latencies_ms),
            "failures": failures,
            "how": how,
        },
        threshold={"p95_ms_under": p95_limit_ms},
        reasons=reasons,
    )


def summary_lines(results: Sequence[GateResult]) -> str:
    return "\n".join(r.line() for r in results)


def blocking_failures(results: Sequence[GateResult]) -> list[GateResult]:
    return [r for r in results if r.blocking and not r.passed]
