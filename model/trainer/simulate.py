"""Training data from simulated games under the current rules (Phase 4b).

The Phase 3 dataset (``datasets/runs/p3-*``, fetched from Elasticsearch) was
recorded under the Phase 2 rules: a random active exit, a Minotaur starting
anywhere, hearing along corridors. A model trained on it has learned that
game, not the one ``config/game.yaml`` now describes. ``simulate_dataset``
plays new bot games in this process with the real game engine
(``trainer.harness.play_game``) under the given rules, keeps each game's own
events, and compacts them exactly as ``trainer.data.compact_game`` compacts
the events it fetches. The result is a dataset file of the same schema, which
``train`` and ``gates`` read unchanged.

Games are split exactly as fetched data is: purposeful games into train and
test by a hash of the game id (``trainer.data.is_test``), aimless games into
the adversarial ``aimless`` set. Game ids are ``sim-<style>-<seed>``, so data
seeds must never overlap the seeds of the fun gate, the ablation or the sweep
(``model/config.yaml``), or the model would be scored on games it saw.

The Minotaur the bots play against is a choice (``decider``): the
rule-based Minotaur, as in Phase 3, or a trained ML Minotaur, so a later
model learns from the situations the ML Minotaur itself creates.
"""

from __future__ import annotations

import dataclasses
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from mazecore.maze import Level
from mazecore.settings import RuleSettings

from trainer.data import DATASET_SCHEMA, compact_game, is_test, utc
from trainer.harness import InProcessDecider, plan, play_game


def simulate_dataset(
    level: Level,
    rules: RuleSettings,
    decider: InProcessDecider,
    *,
    purposeful: Sequence[str],
    aimless: Sequence[str],
    games_per_style: int,
    aimless_games_per_style: int,
    seed: int,
    split_salt: str,
    test_fraction: float,
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    jobs = plan(list(purposeful), games_per_style, seed)
    if aimless and aimless_games_per_style:
        # A separate seed range, after every purposeful game's seed.
        jobs += plan(list(aimless), aimless_games_per_style, seed + games_per_style * len(purposeful))
    games = []
    for number, (style, game_seed) in enumerate(jobs, start=1):
        events: list[dict] = []
        play_game(level, rules, decider, style, game_seed, events_out=events)
        game_id = events[0]["game_id"]
        game = compact_game(game_id, style, events)
        if style in purposeful:
            game["split"] = "test" if is_test(game_id, split_salt, test_fraction) else "train"
        else:
            game["split"] = "aimless"
        games.append(game)
        if progress is not None:
            progress(number, len(jobs))
    now = utc(datetime.now(UTC))
    return {
        "schema": DATASET_SCHEMA,
        "fetched_at": now,
        "window": {"simulated": True, "from": now, "to": now, "days": 0},
        "selection": {
            "purposeful_styles": list(purposeful),
            "aimless_styles": list(aimless),
            "require_manifest": False,
            "runs": [],
            "split_salt": split_salt,
            "test_fraction": test_fraction,
            "simulated": {
                "minotaur": decider.model_version,
                "seed": seed,
                "games_per_style": games_per_style,
                "aimless_games_per_style": aimless_games_per_style,
                "rules": rules_label(rules),
            },
            "counts": {
                "results": dict(sorted(Counter(g["result"] for g in games).items())),
                "valid_by_style": dict(sorted(Counter(g["bot_style"] for g in games).items())),
            },
        },
        "games": games,
        "invalid": [],
    }


def rules_label(rules: RuleSettings) -> dict[str, Any]:
    """The rule settings, as plain values, for metadata and reports."""
    return dataclasses.asdict(rules)


def with_rules(rules: RuleSettings, changes: Mapping[str, Any]) -> RuleSettings:
    """``rules`` with some settings changed (``RuleSettings`` field names), held
    to the loader's rule that the player is faster than the Minotaur."""
    fields = {f.name for f in dataclasses.fields(RuleSettings)}
    unknown = set(changes) - fields
    if unknown:
        raise ValueError(f"unknown rule settings {sorted(unknown)}; known: {sorted(fields)}")
    tuned = dataclasses.replace(rules, **dict(changes))
    if tuned.player_speed <= tuned.speed:
        raise ValueError(f"player_speed {tuned.player_speed} must be greater than the Minotaur speed {tuned.speed}")
    return tuned
