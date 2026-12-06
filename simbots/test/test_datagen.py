"""The dataset generator (simbots.datagen): plans, batches, resume without
duplicate games, and verification against (fake) Elasticsearch."""

from __future__ import annotations

import argparse
import json
import random

import pytest
from mazecore.testing import TOY_RULES, make_toy_level
from test_dataset import bot_game

from simbots import datagen
from simbots.client import GameResult
from simbots.dataset import GameValidator


def test_plan_interleaves_styles_and_fixes_seeds():
    batches = datagen.plan(["exit_rusher", "backtracker"], games_per_style=5, seed=100, batch_size=4)
    jobs = [j for b in batches for j in b]
    assert [len(b) for b in batches] == [4, 4, 2]
    assert [j.style for j in jobs[:4]] == ["exit_rusher", "backtracker"] * 2
    assert [j.seed for j in jobs] == list(range(100, 110))
    assert [j.index for j in jobs] == list(range(10))
    assert datagen.plan(["exit_rusher", "backtracker"], 5, 100, 4) == batches  # deterministic


def test_plan_rejects_empty():
    with pytest.raises(ValueError):
        datagen.plan(["exit_rusher"], 0, 1, 10)


def args_for(tmp_path, **overrides):
    values = dict(
        run_id="test-run",
        url="ws://unused/ws",
        styles="exit_rusher,random_walker",
        games_per_style=3,
        seed=7,
        batch_size=2,
        concurrency=2,
        timeout=5.0,
        max_attempts=2,
        max_batches=0,
        pause=0,
        es_url="",
        time_scale=4.0,
        target="test",
        manifest_dir=str(tmp_path),
        exclusions=str(tmp_path / "exclusions.json"),
        wait=0.0,
    )
    values.update(overrides)
    return argparse.Namespace(**values)


class FakePlayer:
    """Plays instantly; fails the seeds in ``failing`` once each."""

    def __init__(self, failing=()):
        self.failing = set(failing)
        self.calls = []

    async def __call__(self, url, style, seed, timeout):
        self.calls.append(seed)
        if seed in self.failing:
            self.failing.discard(seed)
            return GameResult(style=style, result=None, error="connection reset", seed=seed, game_id=f"bad-{seed}")
        return GameResult(
            style=style, result="escaped", ticks=6, duration_s=0.6, close_code=1000, wall_seconds=0.15,
            game_id=f"game-{seed}", seed=seed,
        )  # fmt: skip


def test_play_records_every_game_and_resumes_only_what_is_missing(tmp_path):
    player = FakePlayer(failing={8, 11})
    assert datagen.run_play(args_for(tmp_path), log=lambda *_: None, player=player) == 1  # two incomplete
    assert sorted(player.calls) == list(range(7, 13))
    manifest = datagen.Manifest.open("test-run", tmp_path)
    assert len(manifest.games) == 6 and len(manifest.complete_games()) == 4

    player.calls.clear()
    assert datagen.run_play(args_for(tmp_path), log=lambda *_: None, player=player) == 0
    assert sorted(player.calls) == [8, 11]  # only the jobs with no complete game
    manifest = datagen.Manifest.open("test-run", tmp_path)
    assert len(manifest.complete_games()) == 6
    assert len({g["game_id"] for g in manifest.complete_games()}) == 6
    # the failed attempts are kept, with their ids, so they can be kept out
    assert {g["game_id"] for g in manifest.games if not g["complete"]} == {"bad-8", "bad-11"}

    player.calls.clear()
    assert datagen.run_play(args_for(tmp_path), log=lambda *_: None, player=player) == 0
    assert player.calls == []  # a finished run plays nothing again: no duplicate games


def test_max_attempts_stops_retrying(tmp_path):
    class AlwaysFails(FakePlayer):
        async def __call__(self, url, style, seed, timeout):
            self.calls.append(seed)
            return GameResult(style=style, result=None, error="down", seed=seed)

    player = AlwaysFails()
    args = args_for(tmp_path, games_per_style=1, max_attempts=2)
    datagen.run_play(args, log=lambda *_: None, player=player)
    datagen.run_play(args, log=lambda *_: None, player=player)
    datagen.run_play(args, log=lambda *_: None, player=player)
    assert sorted(player.calls) == [7, 7, 8, 8]


def test_max_batches_plays_part_of_a_run(tmp_path):
    player = FakePlayer()
    datagen.run_play(args_for(tmp_path, max_batches=1), log=lambda *_: None, player=player)
    assert len(player.calls) == 2


def test_a_different_plan_under_the_same_run_id_is_refused(tmp_path):
    datagen.run_play(args_for(tmp_path), log=lambda *_: None, player=FakePlayer())
    with pytest.raises(SystemExit, match="different plan"):
        datagen.run_play(args_for(tmp_path, seed=8), log=lambda *_: None, player=FakePlayer())


def test_manifest_records_the_configuration(tmp_path):
    datagen.run_play(args_for(tmp_path), log=lambda *_: None, player=FakePlayer())
    data = json.loads((tmp_path / "test-run.json").read_text())
    assert data["kind"] == "mixed" and data["run_id"] == "test-run"
    assert data["config"]["seed"] == 7 and data["config"]["time_scale"] == 4.0
    assert {g["seed"] for g in data["games"]} == set(range(7, 13))


class FakeES:
    url = "http://fake"

    def __init__(self, events_by_game):
        self.events_by_game = events_by_game


@pytest.fixture
def fake_fetch(monkeypatch):
    def install(events_by_game):
        monkeypatch.setattr(datagen, "fetch_games", lambda es, ids: {i: events_by_game.get(i, []) for i in ids})

    return install


def test_verify_marks_valid_and_invalid_games(tmp_path, fake_fetch):
    (tmp_path / "exclusions.json").write_text(json.dumps({"games": [{"game_id": "game-9", "reason": "probe"}]}))
    datagen.run_play(args_for(tmp_path, styles="exit_rusher", games_per_style=4), log=lambda *_: None,
                     player=FakePlayer())  # fmt: skip
    manifest = datagen.Manifest.open("test-run", tmp_path)
    next(g for g in manifest.games if g["game_id"] == "game-8")["late_inputs"] = 2
    manifest.save()
    events = {f"game-{s}": bot_game(f"game-{s}") for s in (7, 8, 9)}  # game-10 never arrived
    fake_fetch(events)
    validator = GameValidator(make_toy_level(), TOY_RULES)
    status = datagen.run_verify(args_for(tmp_path), log=lambda *_: None, es=FakeES(events), validator=validator)
    assert status == 1
    manifest = datagen.Manifest.open("test-run", tmp_path)
    verdicts = {g["game_id"]: g["verdict"] for g in manifest.games}
    assert verdicts == {"game-7": "valid", "game-8": "invalid", "game-9": "invalid", "game-10": "invalid"}
    v = manifest.data["verification"]
    assert v["valid"] == 1 and v["invalid"] == 3 and v["valid_game_ids"] == ["game-7"]
    assert v["events"]["step"] == 6 and v["events_total"] == 1 + 6 + 6 + 1 + 10
    reasons = {e["game_id"]: " ".join(e["problems"]) for e in v["excluded"]}
    assert "late input" in reasons["game-8"] and "probe" in reasons["game-9"]
    assert "no events" in reasons["game-10"]


def test_arrived_waits_for_every_event_family():
    events = bot_game()
    assert datagen.arrived(events, 6)
    assert not datagen.arrived([e for e in events if e["event"] != "minotaur_decision"], 6)
    assert not datagen.arrived([e for e in events if e["event"] != "prediction_outcome"], 6)


def test_query_lists_validated_games(tmp_path, fake_fetch, capsys):
    (tmp_path / "exclusions.json").write_text(json.dumps({"games": []}))
    datagen.run_play(args_for(tmp_path, styles="exit_rusher", games_per_style=2), log=lambda *_: None,
                     player=FakePlayer())  # fmt: skip
    fake_fetch({f"game-{s}": bot_game(f"game-{s}") for s in (7, 8)})
    validator = GameValidator(make_toy_level(), TOY_RULES)
    datagen.run_verify(args_for(tmp_path), log=lambda *_: None, es=FakeES({}), validator=validator)
    out = []
    datagen.run_query(argparse.Namespace(runs="test-run", styles="purposeful", manifest_dir=str(tmp_path),
                                         exclusions=str(tmp_path / "exclusions.json")), log=out.append)  # fmt: skip
    query = json.loads(out[0])["query"]
    assert {"terms": {"game_id.keyword": ["game-7", "game-8"]}} in query["bool"]["filter"]


def test_back_pressure_waits_then_continues(monkeypatch):
    readings = iter([90.0, 50.0])

    class ES:
        def pressure(self):
            return {"heap_used_percent": next(readings), "indexing_bytes": 0, "indexing_limit_bytes": 100}

    monkeypatch.setattr(datagen.time, "sleep", lambda s: None)
    logs = []
    datagen.wait_for_es(ES(), logs.append)
    assert "waiting" in logs[0] and "heap 50" in logs[1]


def test_seeded_bots_are_reproducible():
    """The same seed makes the same random_walker choices (the runner's seeds are meaningful)."""
    from test_client import WELCOME

    from simbots.bots import BOTS

    def choices(seed):
        bot = BOTS["random_walker"](WELCOME, random.Random(seed))
        return [bot.act({"player": [3, 3], "minotaur": None}) for _ in range(20)]

    assert choices(5) == choices(5)
