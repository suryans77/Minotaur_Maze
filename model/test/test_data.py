"""Training data selection (FR-M-06, FR-M-07): window, exclusions, styles, split by game."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from conftest import AIMLESS, PURPOSEFUL, FakeElasticsearch

from trainer.data import DataError, fetch_dataset, is_test, load_dataset, save_dataset, split, summary


def quiet(_):
    pass


def test_split_is_by_game_and_deterministic():
    ids = [f"g{i}" for i in range(2000)]
    first = [is_test(i, "salt", 0.25) for i in ids]
    assert first == [is_test(i, "salt", 0.25) for i in ids]
    assert 0.2 < sum(first) / len(first) < 0.3
    assert first != [is_test(i, "other", 0.25) for i in ids]


def test_purposeful_games_split_aimless_kept_apart(corpus, config, window_end):
    dataset = fetch_dataset(FakeElasticsearch(corpus), config, end=window_end, log=quiet)
    games = dataset["games"]
    assert {g["bot_style"] for g in split(dataset, "train") + split(dataset, "test")} == set(PURPOSEFUL)
    assert {g["bot_style"] for g in split(dataset, "aimless")} == set(AIMLESS)  # never trained on (FR-M-06)
    stats = summary(dataset)
    assert stats["train_test_overlap"] == 0
    assert stats["games"]["train"] and stats["games"]["test"]
    for g in games:
        if g["split"] != "aimless":
            assert g["split"] == ("test" if is_test(g["game_id"], "minotaur-exit-v1", 0.25) else "train")
    assert dataset["selection"]["counts"]["invalid"] == 0 and not dataset["invalid"]
    step = games[0]["steps"][0]
    assert len(step) == 7 and step[0] == 1


def test_excluded_games_never_enter_the_dataset(corpus, config, window_end, tmp_path):
    victim = next(d["game_id"] for d in corpus if d["event"] == "game_end" and d["bot_style"] == "exit_rusher")
    (tmp_path / "exclusions.json").write_text(json.dumps({"games": [{"game_id": victim, "reason": "test"}]}))
    dataset = fetch_dataset(FakeElasticsearch(corpus), config, end=window_end, log=quiet)
    assert victim not in {g["game_id"] for g in dataset["games"]}
    assert dataset["selection"]["counts"]["excluded"] == 1


def test_games_outside_the_window_are_not_read(corpus, config, window_end):
    dataset = fetch_dataset(FakeElasticsearch(corpus), config, end=window_end, log=quiet)
    everything = len(dataset["games"])
    later = window_end + timedelta(days=config["data"]["window_days"] + 1)  # the corpus is before this window
    config["data"]["min_games"] = 0
    assert fetch_dataset(FakeElasticsearch(corpus), config, end=later, log=quiet)["games"] == []
    assert everything > 0


def test_a_broken_game_is_validated_out(corpus, config, window_end):
    victim = next(d["game_id"] for d in corpus if d["event"] == "game_end" and d["bot_style"] == "backtracker")
    damaged = [d for d in corpus if not (d["game_id"] == victim and d["event"] == "step" and d["tick"] == 3)]
    dataset = fetch_dataset(FakeElasticsearch(damaged), config, end=window_end, log=quiet)
    assert victim not in {g["game_id"] for g in dataset["games"]}
    assert [i["game_id"] for i in dataset["invalid"]] == [victim]


def test_too_little_data_is_an_explicit_error(corpus, config, window_end):
    config["data"]["min_games"] = 10_000
    with pytest.raises(DataError, match="only .* valid purposeful games"):
        fetch_dataset(FakeElasticsearch(corpus), config, end=window_end, log=quiet)


def test_manifests_restrict_the_games(corpus, config, window_end, monkeypatch):
    allowed = sorted({d["game_id"] for d in corpus if d["event"] == "game_end"})[:30]
    monkeypatch.setattr("trainer.data.manifest_ids", lambda runs: set(allowed))
    config["data"]["require_manifest"] = True
    dataset = fetch_dataset(FakeElasticsearch(corpus), config, end=window_end, log=quiet)
    assert {g["game_id"] for g in dataset["games"]} <= set(allowed)


def test_dataset_round_trip(corpus, config, window_end, tmp_path):
    dataset = fetch_dataset(FakeElasticsearch(corpus), config, end=window_end, log=quiet)
    save_dataset(dataset, tmp_path / "d.json.gz")
    assert load_dataset(tmp_path / "d.json.gz") == dataset
