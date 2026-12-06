"""Dataset validation (simbots.dataset): a game enters the dataset only if
its indexed events are a complete, coherent record of a real bot game."""

from __future__ import annotations

import copy
import json

import pytest
from mazecore import graph as g
from mazecore.testing import TOY_RULES, make_toy_level

from simbots.dataset import EXCLUSIONS_PATH, GameValidator, load_exclusions, training_query

LEVEL = make_toy_level()  # exits 0 at (1, 1) and 1 at (7, 5)
VALIDATOR = GameValidator(LEVEL, TOY_RULES)


def shortest_path(start, goal):
    to_goal = g.bfs_distances(LEVEL.maze.graph, goal)
    path, cell = [start], start
    while cell != goal:
        cell = min(LEVEL.maze.graph[cell], key=lambda n: to_goal[n])
        path.append(cell)
    return path


def bot_game(game_id="g1", style="exit_rusher", start=(3, 3), active_exit=1, result="escaped", decisions=None):
    """The events a real escaped game writes: a walk to the active exit, one cell per tick."""
    common = {"game_id": game_id, "source": "bot", "bot_style": style, "build": "7"}
    exit_cell = {0: (1, 1), 1: (7, 5)}[active_exit]
    path = shortest_path(start, exit_cell)[1:]
    ticks = len(path)
    events = [{"event": "game_start", "ts": "t0", "active_exit": active_exit, "start_cell": list(start),
               "player_nick": style, **common}]  # fmt: skip
    for tick, (x, y) in enumerate(path, start=1):
        events.append({"event": "step", "ts": f"t{tick}", "tick": tick, "x": x, "y": y, **common})
    for tick in range(1, (ticks if decisions is None else decisions) + 1):
        events.append({"event": "minotaur_decision", "ts": f"d{tick}", **common})
    events.append({"event": "game_end", "ts": "tend", "result": result, "duration_s": round(ticks / 10, 3),
                   "exit_used": active_exit if result == "escaped" else None, "catch_x": None, "catch_y": None,
                   **common})  # fmt: skip
    for pct in range(10, 101, 10):
        events.append({"event": "prediction_outcome", "ts": f"p{pct}", "game_time_pct": pct,
                       "actual_exit": active_exit, **common})  # fmt: skip
    return events


def problems(events, style="exit_rusher", game_id="g1", exclusions=None):
    verdict = VALIDATOR.validate(game_id, events, style, exclusions or {})
    assert verdict.valid == (not verdict.problems)
    return verdict.problems


def test_a_complete_game_is_valid():
    events = bot_game()
    verdict = VALIDATOR.validate("g1", events, "exit_rusher")
    assert verdict.valid, verdict.problems
    assert verdict.result == "escaped"
    assert verdict.events["step"] == verdict.events["minotaur_decision"] == 6
    assert verdict.events["prediction_outcome"] == 10


def test_fallback_decisions_count_as_decisions():
    events = bot_game(decisions=4)
    common = {k: events[0][k] for k in ("game_id", "source", "bot_style", "build")}
    events += [{"event": "fallback", "ts": f"f{i}", **common} for i in range(2)]
    assert problems(events) == []


def test_no_events():
    assert problems([]) == ["no events indexed"]


def test_wrong_bot_style_is_caught():
    """The field-check case from Phase 2: tagged one style, played by something else."""
    assert any("bot_style" in p for p in problems(bot_game(), style="backtracker"))


def test_human_game_is_not_a_bot_game():
    events = bot_game()
    for e in events:
        e["source"], e["bot_style"] = "human", None
    assert any("source=human" in p for p in problems(events))


def test_a_player_that_never_moved_is_invalid():
    events = bot_game()
    for e in events:
        if e["event"] == "step":
            e["x"], e["y"] = 3, 3
    assert "the player never moved" in problems(events)


def test_missing_step_is_a_gap():
    events = [e for e in bot_game() if not (e["event"] == "step" and e["tick"] == 3)]
    assert any("without gaps" in p for p in problems(events))


def test_teleport_is_illegal():
    events = bot_game()
    last = [e for e in events if e["event"] == "step"][-1]
    last["x"], last["y"] = 1, 5  # far from the previous cell
    found = problems(events)
    assert any("illegal move" in p for p in found)


def test_abandoned_game_is_not_played():
    assert any("not a played game" in p for p in problems(bot_game(result="abandoned")))


def test_wrong_duration():
    events = bot_game()
    next(e for e in events if e["event"] == "game_end")["duration_s"] = 9.9
    assert any("duration_s" in p for p in problems(events))


def test_escape_must_end_on_the_active_exit():
    events = bot_game()
    next(e for e in events if e["event"] == "game_end")["exit_used"] = 0
    assert any("escaped through 0" in p for p in problems(events))


def test_ten_prediction_outcomes_required():
    events = [e for e in bot_game() if not (e["event"] == "prediction_outcome" and e["game_time_pct"] == 50)]
    assert any("prediction_outcome" in p for p in problems(events))


def test_too_few_decisions():
    assert any("minotaur_decision" in p for p in problems(bot_game(decisions=3)))


def test_a_document_indexed_twice_is_reported():
    events = bot_game()
    events.append(copy.deepcopy(events[3]) | {"_id": "another-id"})
    assert any("indexed twice" in p for p in problems(events))


def test_two_game_starts():
    events = bot_game()
    events.append(dict(events[0], ts="later"))
    assert any("2 game_start" in p for p in problems(events))


def test_excluded_game_is_never_valid():
    found = problems(bot_game(), exclusions={"g1": "probe game"})
    assert found == ["excluded: probe game"]


def test_committed_exclusions_cover_the_phase2_probe_games():
    exclusions = load_exclusions()
    assert "698f0ecd4f1649d39934e6390fe56352" in exclusions  # field-check
    assert "10b3be7cd307460b9b9c221bb3c0f054" in exclusions  # win-probe
    assert sum("drain-probe" in r for r in exclusions.values()) == 3
    data = json.loads(EXCLUSIONS_PATH.read_text())
    assert all(set(e) >= {"game_id", "reason", "source"} for e in data["games"])


def test_training_query_keeps_purposeful_validated_games_only():
    query = training_query(["a", "b", "x"], {"x": "bad"})
    filters = query["bool"]["filter"]
    assert {"term": {"source.keyword": "bot"}} in filters
    assert {"terms": {"bot_style.keyword": ["backtracker", "exit_rusher"]}} in filters
    assert {"terms": {"game_id.keyword": ["a", "b"]}} in filters
    assert query["bool"]["must_not"] == [{"terms": {"game_id.keyword": ["x"]}}]


def test_training_query_rejects_unknown_styles():
    with pytest.raises(ValueError):
        training_query([], {}, ["speedrunner"])
