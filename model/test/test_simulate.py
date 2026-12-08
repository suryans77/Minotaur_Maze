"""Phase 4b: training data simulated under config/game.yaml, the rules it must
follow, and sweep combinations that keep the player faster than the Minotaur."""

from __future__ import annotations

import dataclasses
import json

import pytest
from mazecore.policy import RuleBasedPolicy
from mazecore.spawn import maze_centre

from trainer.__main__ import EXIT_UNUSABLE, main
from trainer.data import load_dataset, split, summary
from trainer.harness import InProcessDecider
from trainer.simulate import simulate_dataset, with_rules
from trainer.train import possible_exits, rule_mismatches


@pytest.fixture(scope="module")
def simulated(level, rules):
    return simulate_dataset(
        level,
        rules,
        InProcessDecider(RuleBasedPolicy(level, rules)),
        purposeful=["exit_rusher", "backtracker"],
        aimless=["right_turner", "random_walker"],
        games_per_style=12,
        aimless_games_per_style=3,
        seed=900000,
        split_salt="minotaur-exit-v1",
        test_fraction=0.25,
    )


def test_simulated_games_follow_the_committed_rules(simulated, level, rules):
    games = simulated["games"]
    assert len(games) == 2 * 12 + 2 * 3
    assert rule_mismatches(games, level, rules) == []
    centre = maze_centre(level.maze)
    for game in games:
        x, y = game["minotaur_start"]
        assert ((x - centre[0]) ** 2 + (y - centre[1]) ** 2) ** 0.5 <= rules.start_radius
        assert game["active_exit"] in possible_exits(level, rules)
        assert game["result"] in ("escaped", "caught", "timeout")
        assert game["steps"] and [s[0] for s in game["steps"]] == list(range(1, len(game["steps"]) + 1))


def test_simulated_games_are_split_like_fetched_ones(simulated):
    stats = summary(simulated)
    assert stats["train_test_overlap"] == 0
    assert stats["games"]["aimless"] == 6
    assert stats["games"]["train"] + stats["games"]["test"] == 24
    assert {g["bot_style"] for g in split(simulated, "aimless")} == {"right_turner", "random_walker"}
    assert simulated["selection"]["simulated"]["minotaur"] == "rule-based"
    assert simulated["selection"]["simulated"]["rules"]["active_exit"] == "furthest"


def test_possible_exits_follow_the_exit_rule(level, rules):
    # Phase 4c: the start cells are shared out evenly, so every exit is possible.
    assert possible_exits(level, rules) == {0, 1, 2}
    assert possible_exits(level, dataclasses.replace(rules, active_exit="random")) == {0, 1, 2}


def test_phase_2_games_do_not_follow_the_new_rules(simulated, level, rules):
    phase2 = dataclasses.replace(rules, active_exit="random", start_radius=None)
    old = simulate_dataset(
        level,
        phase2,
        InProcessDecider(RuleBasedPolicy(level, phase2)),
        purposeful=["exit_rusher"],
        aimless=[],
        games_per_style=40,
        aimless_games_per_style=0,
        seed=900000,
        split_salt="minotaur-exit-v1",
        test_fraction=0.25,
    )
    assert rule_mismatches(old["games"], level, rules)  # a Phase 3-style dataset is refused
    assert rule_mismatches(old["games"], level, phase2) == []


def test_with_rules_keeps_the_player_faster(rules):
    assert with_rules(rules, {"speed": 0.5}).speed == 0.5
    with pytest.raises(ValueError, match="greater"):
        with_rules(rules, {"speed": rules.player_speed})
    with pytest.raises(ValueError, match="unknown"):
        with_rules(rules, {"minotaur_speed": 0.5})


def test_simulate_command_writes_a_trainable_dataset(config, write_config, tmp_path, capsys):
    out = tmp_path / "sim.json.gz"
    cfg = write_config(config)
    args = ["--config", str(cfg), "simulate", "--out", str(out), "--games-per-style", "6"]
    assert main([*args, "--aimless-games-per-style", "1"]) == 0
    dataset = load_dataset(out)
    assert summary(dataset)["games"]["aimless"] == 2
    assert len(split(dataset, "train")) + len(split(dataset, "test")) == 12
    assert (
        main(["--config", str(cfg), "simulate", "--out", str(out), "--minotaur-model", str(tmp_path)]) == EXIT_UNUSABLE
    )
    assert "no model" in capsys.readouterr().err


def test_sweep_refuses_a_combination_with_a_slower_player(config, write_config, tmp_path, capsys):
    config["sweep"]["combinations"] = [
        {"speed": 0.8, "player_speed": 0.81, "sight_range": None},
        {"speed": 0.9, "player_speed": 0.85, "sight_range": None},
    ]
    assert main(["--config", str(write_config(config)), "sweep", "--out", str(tmp_path / "s.json")]) == EXIT_UNUSABLE
    assert "greater" in capsys.readouterr().err


def test_sweep_reports_every_setting_of_the_selected_combination(config, write_config, tmp_path):
    out = tmp_path / "s.json"
    assert main(["--config", str(write_config(config)), "sweep", "--out", str(out)]) == 0
    report = json.loads(out.read_text())
    assert set(report["selected"]) == {"speed", "player_speed", "sight_range", "catch_rate"}
    assert all(row["player_speed"] > row["speed"] for row in report["combinations"])
