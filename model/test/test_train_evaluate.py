"""Training, metadata and offline scoring (FR-M-07, FR-M-09, FR-M-10, FR-M-18, FR-M-23)."""

from __future__ import annotations

import copy

import pytest
from conftest import FakeElasticsearch
from features.extract import FeatureExtractor
from features.predictor import LightGBMExitPredictor, NearestExitPredictor
from features.replay import CHECKPOINTS
from features.schema import FEATURE_NAMES, schema_fingerprint
from mazecore import track as tr
from mazecore.intercept import InterceptPolicy

from trainer.data import compact_game, fetch_dataset, split
from trainer.evaluate import checkpoint_accuracy, mean_accuracy, replay, wilson
from trainer.harness import InProcessDecider, play_game
from trainer.train import TrainingError, model_version_for, read_metadata, train


@pytest.fixture
def dataset(corpus, config, window_end):
    return fetch_dataset(FakeElasticsearch(corpus), config, end=window_end, log=lambda _: None)


@pytest.fixture
def trained(dataset, config, level, rules, tmp_path):
    out = tmp_path / "model"
    train(dataset, config, level, rules, out, build="41", commit="c0ffee", log=lambda _: None)
    return out


def test_metadata_traces_the_model(trained, dataset):
    meta = read_metadata(trained)
    assert meta["model_version"] == "model-41" and meta["build"] == "41" and meta["git_commit"] == "c0ffee"
    assert meta["data_window"] == dataset["window"] and meta["data_window"]["days"] == 7
    assert meta["data"]["train_rows"] == sum(len(g["steps"]) for g in split(dataset, "train"))
    assert meta["data"]["games"]["train"] == len(split(dataset, "train"))
    assert meta["data"]["train_test_overlap"] == 0
    assert meta["features"]["schema"] == schema_fingerprint() and meta["features"]["names"] == list(FEATURE_NAMES)
    assert meta["hyperparameters"]["objective"] == "multiclass" and "num_boost_round" in meta["hyperparameters"]
    assert meta["trained_at"].endswith("Z") and meta["config_hash"]
    assert meta["metrics"] == {} and meta["gates"] == {}  # measured later, never invented here


def test_the_model_loads_as_the_service_loads_it(trained, level, rules):
    predictor = LightGBMExitPredictor.load(trained, level, rules)
    assert predictor.predict(tr.EMPTY, 1, sorted(level.minotaur_graph())[0]).exit in (0, 1, 2)


def test_build_numbers_become_tag_safe_versions():
    assert model_version_for("17") == "model-17" and model_version_for("") == "model-dev"
    with pytest.raises(TrainingError):
        model_version_for("1;rm")


def test_training_refuses_leaky_or_unusable_data(dataset, config, level, rules, tmp_path):
    leaky = copy.deepcopy(dataset)
    leaky["games"].append({**split(leaky, "train")[0], "split": "test"})
    with pytest.raises(TrainingError, match="both"):
        train(leaky, config, level, rules, tmp_path / "a", build="1", commit="x", log=lambda _: None)
    one_label = copy.deepcopy(dataset)
    one_label["games"] = [g for g in one_label["games"] if g["split"] != "train" or g["active_exit"] == 1]
    with pytest.raises(TrainingError, match="every exit the rules can choose"):
        train(one_label, config, level, rules, tmp_path / "b", build="1", commit="x", log=lambda _: None)
    other_rules = copy.deepcopy(dataset)
    split(other_rules, "train")[0]["active_exit"] = 0  # a Phase 2 game: random exit
    with pytest.raises(TrainingError, match="other rules"):
        train(other_rules, config, level, rules, tmp_path / "d", build="1", commit="x", log=lambda _: None)
    far_minotaur = copy.deepcopy(dataset)
    split(far_minotaur, "test")[0]["minotaur_start"] = [1, 1]  # far from the middle
    with pytest.raises(TrainingError, match="other rules"):
        train(far_minotaur, config, level, rules, tmp_path / "e", build="1", commit="x", log=lambda _: None)
    other_schema = copy.deepcopy(config)
    other_schema["features"]["schema_version"] = 99
    with pytest.raises(TrainingError, match="schema"):
        train(dataset, other_schema, level, rules, tmp_path / "c", build="1", commit="x", log=lambda _: None)


def test_checkpoint_scoring_counts_null_as_incorrect(dataset, level, rules):
    games = [replay(g) for g in split(dataset, "test")]
    tables = checkpoint_accuracy(games, {"baseline": NearestExitPredictor(level, rules)})
    table = tables["baseline"]
    assert list(table) == list(CHECKPOINTS) and all(row["n"] == len(games) for row in table.values())

    class Silent:
        def predict(self, track, tick, minotaur):
            return NearestExitPredictor(level, rules).predict(tr.EMPTY, tick, minotaur)  # always None

    silent = checkpoint_accuracy(games, {"silent": Silent()})["silent"]
    assert all(row["correct"] == 0 and row["accuracy"] == 0 for row in silent.values())
    assert mean_accuracy(table) == round(sum(r["correct"] for r in table.values()) / (10 * len(games)), 4)


def test_wilson_interval():
    assert wilson(0, 0) is None
    low, high = wilson(50, 100)
    assert low < 0.5 < high and round(high - 0.5, 2) == round(0.5 - low, 2)


def test_a_live_ml_game_and_its_logged_events_give_the_same_features(trained, level, rules):
    """FR-M-23 end to end: the ML Minotaur plays a real in-process game; the
    features its predictor was given at every tick equal the features the
    trainer rebuilds from that game's logged events."""
    model = LightGBMExitPredictor.load(trained, level, rules)

    class Recording:
        model_version = model.model_version

        def __init__(self):
            self.calls = []

        def predict(self, track, tick, minotaur):
            self.calls.append((track, tick, minotaur))
            return model.predict(track, tick, minotaur)

    extractor = FeatureExtractor(level, rules)
    checked = 0
    for style, seed in (("exit_rusher", 77), ("backtracker", 78), ("exit_rusher", 79)):
        recording = Recording()
        events: list[dict] = []
        play_game(
            level, rules, InProcessDecider(InterceptPolicy(level, rules, recording)), style, seed, events_out=events
        )
        game = replay(compact_game(events[0]["game_id"], style, events))
        assert len(recording.calls) == game.ticks
        for tick, served in enumerate(recording.calls, start=1):
            offline = game.question(tick)
            assert served == offline
            a, b = extractor.extract(*served), extractor.extract(*offline)
            assert all((x != x and y != y) or x == y for x, y in zip(a, b, strict=True))
            checked += 1
    assert checked > 50
