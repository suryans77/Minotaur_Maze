"""Exit predictors over the shared features (FR-M-23, FR-M-18, FR-M-05).

* ``LightGBMExitPredictor``: a trained model directory (``model.txt``, the
  LightGBM text model, and ``metadata.json``), loaded by both the minotaur
  service and the model pipeline's gates, so the candidate the gates measure
  is scored by exactly the code that will serve it.
* ``NearestExitPredictor``: the "nearest exit" baseline (FR-M-18), the exit
  with the shortest walkable path from the last observed cell, ``None``
  before any observation. The same rule as the rule-based Minotaur's
  ``predicted_exit`` (Appendix D).

A model is refused (``ModelLoadError``) unless its metadata names this
feature schema's fingerprint and its feature names are this schema's, in
order. Serving a model trained on other columns would silently score the
wrong inputs.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from mazecore.intercept import ExitPrediction
from mazecore.maze import Cell, Level
from mazecore.settings import RuleSettings
from mazecore.track import Track

from features.extract import FeatureExtractor
from features.schema import EXIT_COUNT, FEATURE_NAMES, schema_fingerprint

MODEL_FILE = "model.txt"
METADATA_FILE = "metadata.json"
BASELINE_VERSION = "nearest-exit"


class ModelLoadError(RuntimeError):
    """A model directory that must not be served."""


def has_model(directory: Path | str) -> bool:
    return (Path(directory) / MODEL_FILE).is_file()


def read_metadata(directory: Path | str) -> dict[str, Any]:
    path = Path(directory) / METADATA_FILE
    try:
        metadata = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ModelLoadError(f"{path}: {exc}") from exc
    if not isinstance(metadata, dict):
        raise ModelLoadError(f"{path}: not a JSON object")
    return metadata


class NearestExitPredictor:
    model_version = BASELINE_VERSION

    def __init__(self, level: Level, rules: RuleSettings) -> None:
        self.extractor = FeatureExtractor(level, rules)

    def predict(self, track: Track, tick: int, minotaur: Cell) -> ExitPrediction:
        return ExitPrediction(None if not track else self.extractor.nearest_exit(track[-1].cell), None)


class LightGBMExitPredictor:
    """A trained exit predictor. ``predict`` returns the most probable exit
    (ties to the lowest id) and its probability."""

    def __init__(self, booster: Any, extractor: FeatureExtractor, model_version: str) -> None:
        self.booster = booster
        self.extractor = extractor
        self.model_version = model_version

    @classmethod
    def load(cls, directory: Path | str, level: Level, rules: RuleSettings) -> LightGBMExitPredictor:
        import lightgbm as lgb  # imported here: the rest of the package has no ML dependency

        directory = Path(directory)
        metadata = read_metadata(directory)
        version = metadata.get("model_version")
        if not isinstance(version, str) or not version.startswith("model-"):
            raise ModelLoadError(f"metadata model_version {version!r} is not model-<build>")
        expected = schema_fingerprint()
        found = (metadata.get("features") or {}).get("schema")
        if found != expected:
            raise ModelLoadError(f"model feature schema {found!r} is not this code's {expected!r}")
        try:
            booster = lgb.Booster(model_file=str(directory / MODEL_FILE))
        except Exception as exc:  # LightGBMError, OSError
            raise ModelLoadError(f"{directory / MODEL_FILE}: {exc}") from exc
        if tuple(booster.feature_name()) != FEATURE_NAMES:
            raise ModelLoadError("model feature names differ from the schema")
        if booster.num_model_per_iteration() != EXIT_COUNT:
            raise ModelLoadError(f"model has {booster.num_model_per_iteration()} classes, not {EXIT_COUNT}")
        return cls(booster, FeatureExtractor(level, rules), version)

    def probabilities(self, rows: Sequence[Sequence[float]]):
        import numpy as np

        return self.booster.predict(np.asarray(rows, dtype=np.float64), num_threads=1)

    def predict(self, track: Track, tick: int, minotaur: Cell) -> ExitPrediction:
        proba = self.probabilities([self.extractor.extract(track, tick, minotaur)])[0]
        best = max(range(EXIT_COUNT), key=lambda i: (proba[i], -i))
        return ExitPrediction(best, round(float(proba[best]), 4), tuple(float(p) for p in proba))
