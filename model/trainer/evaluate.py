"""Offline scoring of exit predictors (FR-M-10, FR-M-18, SRS Appendix B
"Offline scoring").

Held-out games are replayed (``features.replay``) and every predictor is
asked, at each checkpoint ``p`` in 10, 20 ... 100 % of game time, the
question the live decision for tick ``t_p = ceil(p * T / 100)`` faced, with
exactly the observations that decision had. A ``None`` prediction counts as
incorrect. The same games, checkpoints and observations are used for every
predictor, so the numbers are directly comparable:

* ``candidate``: the model just trained;
* ``production``: the model currently deployed, or the rule-based Minotaur,
  whose ``predicted_exit`` is the nearest-exit rule (Appendix D);
* ``baseline``: "nearest exit" (FR-M-18);
* the 33 % uniform-random floor (three exits, FR-G-03).

Accuracy here is prediction accuracy. It is never a catch rate.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from features.replay import CHECKPOINTS, ReplayedGame, checkpoint_tick, replay_knowledge
from mazecore.maze import Cell
from mazecore.track import Track

RANDOM_FLOOR = 1 / 3
Question = tuple[Track, int, Cell]


def replay(game: Mapping[str, Any]) -> ReplayedGame:
    """A compact dataset game (``trainer.data``) as a replayed game."""
    start = {
        "start_cell": game["start_cell"],
        "minotaur_seen": game["minotaur_seen"],
        "minotaur_start": game["minotaur_start"],
    }
    steps = [
        {
            "tick": t,
            "x": x,
            "y": y,
            "minotaur_seen": bool(s),
            "minotaur_heard": bool(h),
            "minotaur_x": mx,
            "minotaur_y": my,
        }
        for t, x, y, s, h, mx, my in game["steps"]
    ]
    return ReplayedGame(
        game_id=game["game_id"],
        bot_style=game["bot_style"],
        source="bot",
        active_exit=game["active_exit"],
        result=game.get("result"),
        knowledge=replay_knowledge(start, steps),
    )


def predict_many(predictor: Any, items: Sequence[Question]) -> list[int | None]:
    """Predictions for many (track, tick, minotaur) questions; one batched call for a model."""
    if not items:
        return []
    if hasattr(predictor, "probabilities"):
        rows = [predictor.extractor.extract(*item) for item in items]
        proba = predictor.probabilities(rows)
        return [max(range(len(p)), key=lambda i, p=p: (p[i], -i)) for p in proba]
    return [predictor.predict(*item).exit for item in items]


def wilson(correct: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95 % Wilson score interval for an accuracy."""
    if n == 0:
        return None
    p = correct / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (round(centre - half, 4), round(centre + half, 4))


def checkpoint_accuracy(
    games: Sequence[ReplayedGame], predictors: Mapping[str, Any]
) -> dict[str, dict[int, dict[str, Any]]]:
    """``{name: {pct: {"correct", "n", "accuracy", "ci95"}}}`` for every predictor."""
    questions = [(g, pct, checkpoint_tick(pct, g.ticks)) for g in games for pct in CHECKPOINTS]
    items = [g.question(tick) for g, _, tick in questions]
    result: dict[str, dict[int, dict[str, Any]]] = {}
    for name, predictor in predictors.items():
        predictions = predict_many(predictor, items)
        table: dict[int, dict[str, Any]] = {}
        for pct in CHECKPOINTS:
            hits = [p == g.active_exit for (g, q, _), p in zip(questions, predictions, strict=True) if q == pct]
            n, correct = len(hits), sum(hits)
            table[pct] = {
                "correct": correct,
                "n": n,
                "accuracy": round(correct / n, 4) if n else None,
                "ci95": wilson(correct, n),
            }
        result[name] = table
    return result


def mean_accuracy(table: Mapping[int, Mapping[str, Any]]) -> float | None:
    """Accuracy over all ten checkpoints pooled: the live ``prediction_outcome``
    cadence, so it is the number live accuracy is compared with (FR-M-16)."""
    n = sum(row["n"] for row in table.values())
    return round(sum(row["correct"] for row in table.values()) / n, 4) if n else None


def beats_floor_throughout(table: Mapping[int, Mapping[str, Any]]) -> bool:
    return all(row["accuracy"] is not None and row["accuracy"] > RANDOM_FLOOR for row in table.values())


def report_table(tables: Mapping[str, Mapping[int, Mapping[str, Any]]]) -> str:
    names = list(tables)
    header = f"{'game time':>9} {'n':>5} " + " ".join(f"{name:>12}" for name in names) + f" {'floor':>7}"
    lines = [header, "-" * len(header)]
    for pct in CHECKPOINTS:
        n = tables[names[0]][pct]["n"]
        cells = " ".join(f"{100 * (tables[name][pct]['accuracy'] or 0):>11.1f}%" for name in names)
        lines.append(f"{pct:>8}% {n:>5} {cells} {100 * RANDOM_FLOOR:>6.1f}%")
    means = " ".join(f"{100 * (mean_accuracy(tables[name]) or 0):>11.1f}%" for name in names)
    lines.append(f"{'mean':>9} {'':>5} {means}")
    return "\n".join(lines)
