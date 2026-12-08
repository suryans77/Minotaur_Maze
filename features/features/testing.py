"""A tiny trained model for the features, minotaur and model test suites.

``write_tiny_model`` trains a 20-tree LightGBM exit predictor whose label is
the nearest exit to a single observed cell, and saves it exactly as the
trainer does (``model.txt`` and ``metadata.json``). It is a fixture, not a
real model: it says nothing about how well the real one predicts.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from mazecore.maze import Level
from mazecore.settings import RuleSettings
from mazecore.track import SIGHTING, Sighting

from features.extract import FeatureExtractor
from features.predictor import METADATA_FILE, MODEL_FILE
from features.schema import FEATURE_NAMES, schema_fingerprint


def write_tiny_model(
    level: Level,
    rules: RuleSettings,
    directory: Path,
    *,
    model_version: str = "model-7",
    fingerprint: str | None = None,
) -> Path:
    import lightgbm as lgb
    import numpy as np

    extractor = FeatureExtractor(level, rules)
    rng = random.Random(1)
    cells = sorted(level.maze.walkable)
    rows, labels = [], []
    for _ in range(600):
        cell = rng.choice(cells)
        rows.append(extractor.extract((Sighting(cell, 5, SIGHTING),), 10, cells[0]))
        labels.append(extractor.nearest_exit(cell))
    params = {"objective": "multiclass", "num_class": 3, "verbose": -1, "num_threads": 1, "seed": 1}
    data = lgb.Dataset(np.asarray(rows), label=labels, feature_name=list(FEATURE_NAMES))
    booster = lgb.train(params, data, num_boost_round=20)
    directory.mkdir(parents=True, exist_ok=True)
    booster.save_model(str(directory / MODEL_FILE))
    metadata = {"model_version": model_version, "features": {"schema": fingerprint or schema_fingerprint()}}
    (directory / METADATA_FILE).write_text(json.dumps(metadata))
    return directory
