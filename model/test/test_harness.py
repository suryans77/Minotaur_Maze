"""The in-process simulation harness: real rules, real bots, deterministic by seed."""

from __future__ import annotations

from mazecore.policy import RuleBasedPolicy

from trainer.harness import InProcessDecider, catch_summary, percentile, plan, play_game, run_games


def test_plan_matches_simbots_run():
    assert plan(["a", "b"], 2, 100) == [("a", 100), ("b", 101), ("a", 102), ("b", 103)]


def test_same_seed_same_game(level, rules):
    decider = InProcessDecider(RuleBasedPolicy(level, rules))
    first = play_game(level, rules, decider, "exit_rusher", 5)
    again = play_game(level, rules, decider, "exit_rusher", 5)
    assert first == again and first.finished and first.fallbacks == 0


def test_every_decision_goes_through_the_strict_schema(level, rules):
    decider = InProcessDecider(RuleBasedPolicy(level, rules), record=True)
    game = play_game(level, rules, decider, "backtracker", 9)
    assert len(decider.requests) == len(decider.latencies_ms) == game.ticks


def test_resume_skips_finished_games(level, rules, tmp_path):
    log = tmp_path / "runs.jsonl"
    decider = InProcessDecider(RuleBasedPolicy(level, rules))
    first = run_games(level, rules, decider, ["exit_rusher"], 3, 50, resume=log)
    assert len(log.read_text().splitlines()) == 3
    counting = InProcessDecider(RuleBasedPolicy(level, rules))
    again = run_games(level, rules, counting, ["exit_rusher"], 4, 50, resume=log)
    assert again[:3] == first and len(log.read_text().splitlines()) == 4
    assert counting.latencies_ms and len(counting.latencies_ms) == again[3].ticks  # only the new game played


def test_catch_summary_counts():
    from trainer.harness import SimGame

    games = [
        SimGame("exit_rusher", i, r, 10, "rule-based")
        for i, r in enumerate(["caught", "escaped", "timeout", "caught", "abandoned"])
    ]
    s = catch_summary(games)
    assert (s["caught"], s["finished"], s["incomplete"], s["catch_rate"]) == (2, 4, 1, 0.5)


def test_percentile_nearest_rank():
    assert percentile(list(range(1, 101)), 95) == 95 and percentile([], 95) is None
    assert percentile([3.0], 95) == 3.0
