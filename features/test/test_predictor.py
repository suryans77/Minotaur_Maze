"""Loading and scoring a trained exit predictor (features.predictor)."""

from __future__ import annotations

import pytest
from mazecore import track as tr

from features.predictor import (
    METADATA_FILE,
    MODEL_FILE,
    LightGBMExitPredictor,
    ModelLoadError,
    NearestExitPredictor,
    has_model,
)
from features.testing import write_tiny_model


def tiny_model(level, rules, directory, *, fingerprint=None, version="model-7"):
    return write_tiny_model(level, rules, directory, model_version=version, fingerprint=fingerprint)


def test_load_and_predict(level, rules, tmp_path):
    directory = tiny_model(level, rules, tmp_path / "m")
    assert has_model(directory)
    predictor = LightGBMExitPredictor.load(directory, level, rules)
    assert predictor.model_version == "model-7"
    exit_cell = next(e.cell for e in level.maze.exits if e.id == 2)
    near = min(
        (c for c in level.maze.walkable if c != exit_cell),
        key=lambda c: level.maze.exit_distances[2][c],
    )
    prediction = predictor.predict((tr.Sighting(near, 5, tr.SIGHTING),), 10, near)
    assert prediction.exit == 2 and 0.0 <= prediction.confidence <= 1.0


def test_a_model_for_another_schema_is_refused(level, rules, tmp_path):
    directory = tiny_model(level, rules, tmp_path / "m", fingerprint="0" * 16)
    with pytest.raises(ModelLoadError, match="schema"):
        LightGBMExitPredictor.load(directory, level, rules)


def test_bad_metadata_is_refused(level, rules, tmp_path):
    directory = tiny_model(level, rules, tmp_path / "m", version="latest")
    with pytest.raises(ModelLoadError, match="model_version"):
        LightGBMExitPredictor.load(directory, level, rules)
    (directory / METADATA_FILE).write_text("{not json")
    with pytest.raises(ModelLoadError):
        LightGBMExitPredictor.load(directory, level, rules)


def test_a_corrupt_model_file_is_refused(level, rules, tmp_path):
    directory = tiny_model(level, rules, tmp_path / "m")
    (directory / MODEL_FILE).write_text("garbage")
    with pytest.raises(ModelLoadError):
        LightGBMExitPredictor.load(directory, level, rules)


def test_no_model_directory(tmp_path):
    assert not has_model(tmp_path)


def test_nearest_exit_baseline(level, rules):
    baseline = NearestExitPredictor(level, rules)
    cell = sorted(level.maze.walkable)[30]
    assert baseline.predict(tr.EMPTY, 5, cell).exit is None  # nothing observed: null, scored incorrect
    expected = min(range(3), key=lambda i: (level.maze.exit_distances[i][cell], i))
    assert baseline.predict((tr.Sighting(cell, 1, tr.NOISE),), 5, cell).exit == expected
