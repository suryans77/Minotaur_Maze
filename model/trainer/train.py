"""Train the LightGBM exit predictor and save it with its metadata (SRS 4.1,
FR-M-07, FR-M-09).

One row per decision tick of every training game: the features the live
decision for that tick computes (``features.extract`` on the replayed track),
labelled with the game's active exit. Training uses only the ``train`` split
of the purposeful games (``trainer.data``); test and aimless games are never
seen here.

The model directory holds two files, both baked into the image:

* ``model.txt``: LightGBM's text model (deterministic, human-readable);
* ``metadata.json``: everything that traces the model (NFR-11): version,
  Git commit, Jenkins build, data window, row and game counts, feature
  schema, hyperparameters, metrics, gate results and training time.
"""

from __future__ import annotations

import dataclasses
import json
import math
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from features.extract import FeatureExtractor
from features.predictor import METADATA_FILE, MODEL_FILE, LightGBMExitPredictor
from features.schema import FEATURE_NAMES, SCHEMA_VERSION, schema_description, schema_fingerprint
from mazecore.confighash import config_hash
from mazecore.maze import Level
from mazecore.settings import FURTHEST_EXIT, RuleSettings

from trainer.data import split, summary, utc
from trainer.evaluate import replay


class TrainingError(RuntimeError):
    pass


def model_version_for(build: str) -> str:
    """``model-<build>`` (FR-G-14); a local run without a Jenkins build is ``model-dev``."""
    build = build.strip() or "dev"
    if not all(c.isalnum() or c in "-." for c in build):
        raise TrainingError(f"build {build!r} cannot be part of an image tag")
    return f"model-{build}"


def possible_exits(level: Level, rules: RuleSettings) -> set[int]:
    """The exits a game can have as its active exit under these rules: every
    exit when it is chosen at random; with ``game.active_exit: furthest``,
    only the exits furthest from some start cell. The model keeps one class per
    exit either way (the schema's ``EXIT_COUNT``); a class the rules never
    choose simply has no training rows."""
    if rules.active_exit == FURTHEST_EXIT:
        from app.rules import Rules  # game/ is on sys.path (trainer.paths)

        chooser = Rules(level, rules)
        return {chooser.furthest_exit(start) for start in level.start_cells}
    return {e.id for e in level.maze.exits}


def rule_mismatches(games: Sequence[Mapping[str, Any]], level: Level, rules: RuleSettings) -> list[str]:
    """Ids of games whose start breaks the current rules for the active exit
    (``game.active_exit: furthest``) or the Minotaur's start
    (``minotaur.start_radius``): games recorded under other rules, such as the
    Phase 3 dataset, which must never train a model for these."""
    from mazecore.spawn import maze_centre

    furthest = None
    if rules.active_exit == FURTHEST_EXIT:
        from app.rules import Rules

        furthest = Rules(level, rules).furthest_exit
    centre = maze_centre(level.maze)
    bad = []
    for game in games:
        start = tuple(game["start_cell"])
        wrong_exit = furthest is not None and game["active_exit"] != furthest(start)
        far = rules.start_radius is not None and math.dist(tuple(game["minotaur_start"]), centre) > rules.start_radius
        if wrong_exit or far:
            bad.append(game["game_id"])
    return bad


def training_rows(games: Sequence[Mapping[str, Any]], extractor: FeatureExtractor, equal_weights: bool):
    rows: list[list[float]] = []
    labels: list[int] = []
    weights: list[float] = []
    for game in games:
        replayed = replay(game)
        if replayed.active_exit not in (0, 1, 2):
            raise TrainingError(f"game {game['game_id']}: label {replayed.active_exit!r} is not an exit id")
        weight = 1.0 / replayed.ticks if equal_weights else 1.0
        for tick in range(1, replayed.ticks + 1):
            rows.append(extractor.extract(*replayed.question(tick)))
            labels.append(replayed.active_exit)
            weights.append(weight)
    if equal_weights and weights:
        scale = len(weights) / sum(weights)
        weights = [w * scale for w in weights]
    return rows, labels, weights


def train(
    dataset: Mapping[str, Any],
    config: Mapping[str, Any],
    level: Level,
    rules: RuleSettings,
    out_dir: Path,
    *,
    build: str,
    commit: str,
    log=print,
) -> dict[str, Any]:
    """Fit the model, write ``model.txt`` and a first ``metadata.json``, return the metadata."""
    import lightgbm as lgb
    import numpy as np

    if config["features"]["schema_version"] != SCHEMA_VERSION:
        raise TrainingError(
            f"model/config.yaml asks for feature schema {config['features']['schema_version']}, "
            f"the features package implements {SCHEMA_VERSION}"
        )
    train_games = split(dataset, "train")
    stats = summary(dataset)
    if stats["train_test_overlap"]:
        raise TrainingError("a game is in both the train and the test split")
    if not train_games or not split(dataset, "test"):
        raise TrainingError("need games in both the train and the test split")
    mismatched = rule_mismatches(train_games + split(dataset, "test"), level, rules)
    if mismatched:
        raise TrainingError(
            f"{len(mismatched)} games were played under other rules than config/game.yaml "
            f"(e.g. {mismatched[:3]}): record a dataset under these rules (trainer simulate)"
        )
    labels_seen = {g["active_exit"] for g in train_games}
    possible = possible_exits(level, rules)
    if labels_seen != possible:
        raise TrainingError(
            f"training games cover exits {sorted(labels_seen)}, not every exit the rules can choose "
            f"({sorted(possible)}, game.active_exit {rules.active_exit})"
        )

    extractor = FeatureExtractor(level, rules)
    training = config["training"]
    rows, labels, weights = training_rows(train_games, extractor, training["weight_games_equally"])
    log(f"training on {len(rows)} rows from {len(train_games)} games")
    params = dict(training["hyperparameters"])
    started = time.perf_counter()
    data = lgb.Dataset(
        np.asarray(rows, dtype=np.float64), label=labels, weight=weights, feature_name=list(FEATURE_NAMES)
    )
    booster = lgb.train(params, data, num_boost_round=training["num_boost_round"])
    seconds = round(time.perf_counter() - started, 2)

    version = model_version_for(build)
    out_dir.mkdir(parents=True, exist_ok=True)
    booster.save_model(str(out_dir / MODEL_FILE))
    importance = dict(zip(FEATURE_NAMES, booster.feature_importance("gain").round(1).tolist(), strict=True))
    metadata = {
        "model_version": version,
        "algorithm": "lightgbm multiclass exit predictor",
        "git_commit": commit,
        "build": build,
        "trained_at": utc(datetime.now(UTC)),
        "training_seconds": seconds,
        "config_hash": config_hash(),
        "rules": dataclasses.asdict(rules),
        "data_window": dataset["window"],
        "data": {
            "selection": dataset["selection"],
            "games": stats["games"],
            "rows": stats["rows"],
            "train_rows": len(rows),
            "games_by_style": stats["by_style"],
            "invalid_games": len(dataset.get("invalid", [])),
            "train_test_overlap": 0,
        },
        "features": {"schema": schema_fingerprint(), **schema_description()},
        "hyperparameters": {**params, "num_boost_round": training["num_boost_round"]},
        "feature_importance_gain": importance,
        "metrics": {},
        "gates": {},
    }
    write_metadata(out_dir, metadata)
    LightGBMExitPredictor.load(out_dir, level, rules)  # the saved model must load as the service loads it
    return metadata


def write_metadata(directory: Path, metadata: Mapping[str, Any]) -> None:
    (directory / METADATA_FILE).write_text(json.dumps(metadata, indent=1, sort_keys=False) + "\n")


def read_metadata(directory: Path) -> dict[str, Any]:
    return json.loads((directory / METADATA_FILE).read_text())
