"""A*, the configuration fingerprint, Minotaur starts and the decision API schema
(SRS Appendix D, FR-G-04, FR-G-20)."""

from __future__ import annotations

import json
import math
import random

import pytest
import yaml
from pydantic import ValidationError

from mazecore import graph as g
from mazecore.confighash import config_hash, fingerprint
from mazecore.decision_api import MAX_MEMORY_BYTES, DecisionRequest, DecisionResponse
from mazecore.maze import DEFAULT_CONFIG_PATH, DEFAULT_MAZE_PATH
from mazecore.spawn import (
    choose_minotaur_start,
    eligible_minotaur_starts,
    maze_centre,
    validate_minotaur_starts,
)

# --- A* -----------------------------------------------------------------------------


def test_astar_finds_a_shortest_route_on_the_real_maze(level):
    graph = level.maze.graph
    cells = sorted(graph)
    rng = random.Random(3)
    for _ in range(50):
        a, b = rng.choice(cells), rng.choice(cells)
        route = g.astar(graph, a, b, g.manhattan)
        assert route is not None and route[0] == a and route[-1] == b
        assert len(route) - 1 == g.bfs_distances(graph, a)[b]
        assert g.is_route(graph, route, a, b) or a == b


def test_astar_returns_none_when_unreachable():
    graph = {(0, 0): [(1, 0)], (1, 0): [(0, 0)], (5, 5): []}
    assert g.astar(graph, (0, 0), (5, 5), g.manhattan) is None
    assert g.astar(graph, (0, 0), (9, 9), g.manhattan) is None


# --- config_hash ------------------------------------------------------------------------


def test_config_hash_is_sixteen_hex_characters():
    value = config_hash()
    assert len(value) == 16 and all(c in "0123456789abcdef" for c in value)


def test_comments_and_formatting_do_not_change_the_hash(tmp_path):
    config = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    reformatted = tmp_path / "game.yaml"
    reformatted.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")  # no comments
    maze = tmp_path / "maze.json"
    maze.write_text(json.dumps(json.loads(DEFAULT_MAZE_PATH.read_text(encoding="utf-8")), indent=4))
    assert config_hash(reformatted, maze) == config_hash()


def test_any_setting_or_level_change_changes_the_hash():
    config = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    level = json.loads(DEFAULT_MAZE_PATH.read_text(encoding="utf-8"))
    base = fingerprint(config, level)
    speed = config["minotaur"]["speed"]
    config["minotaur"]["speed"] = 0.5
    assert fingerprint(config, level) != base
    config["minotaur"]["speed"] = speed
    assert fingerprint(config, level) == base
    config["game"]["active_exit"] = "random"
    assert fingerprint(config, level) != base
    config["game"]["active_exit"] = "furthest"
    level["exits"][0]["cell"] = [99, 99]
    assert fingerprint(config, level) != base


# --- Minotaur start (FR-G-20) ---------------------------------------------------------


def test_every_start_cell_has_eligible_minotaur_starts(level, rules):
    assert validate_minotaur_starts(level, rules.min_start_distance) == []


def test_eligible_minotaur_starts_follow_fr_g_20(level, rules):
    region = level.minotaur_graph()
    for start in level.start_cells:
        distance = g.bfs_distances(level.maze.graph, start)
        cells = eligible_minotaur_starts(level, start, rules.min_start_distance)
        assert cells
        for cell in cells:
            assert level.maze.is_walkable(cell)
            assert cell not in level.all_safe_cells
            assert region[cell], "needs a neighbour the Minotaur may enter"
            assert distance[cell] >= rules.min_start_distance


def test_minotaur_start_varies_and_stays_valid(level, rules):
    rng = random.Random(11)
    start = level.start_cells[0]
    picks = {choose_minotaur_start(level, start, rules.min_start_distance, rng) for _ in range(100)}
    assert len(picks) > 10
    assert picks <= set(eligible_minotaur_starts(level, start, rules.min_start_distance))


def test_every_start_cell_has_a_minotaur_start_around_the_middle(level, rules):
    """Phase 4b: the committed minotaur.start_radius leaves a start for every player start."""
    assert rules.start_radius is not None
    assert validate_minotaur_starts(level, rules.min_start_distance, rules.start_radius) == []


@pytest.mark.parametrize("radius", [3, 4, 6])
def test_minotaur_starts_around_the_middle_keep_fr_g_20(level, rules, radius):
    centre = maze_centre(level.maze)
    assert centre == (12.0, 12.0)  # the 25 x 25 committed maze
    region = level.minotaur_graph()
    for start in level.start_cells:
        anywhere = set(eligible_minotaur_starts(level, start, rules.min_start_distance))
        near = eligible_minotaur_starts(level, start, rules.min_start_distance, region, radius)
        assert near and set(near) <= anywhere
        assert all(math.dist(cell, centre) <= radius for cell in near)
        rng = random.Random(5)
        picks = {
            choose_minotaur_start(level, start, rules.min_start_distance, rng, region, radius)
            for _ in range(40)
        }
        assert picks <= set(near)


def test_a_radius_with_no_cell_far_enough_fails_level_validation(level, rules):
    violations = validate_minotaur_starts(level, rules.min_start_distance, 1)
    assert violations and all("middle of the maze" in v.message for v in violations)


def test_an_impossible_distance_fails_level_validation(level):
    violations = validate_minotaur_starts(level, 10_000)
    assert len(violations) == len(level.start_cells)
    assert all(v.code == "FR-G-20" for v in violations)


# --- decision API schema (Appendix D) ------------------------------------------------------

REQUEST = {
    "game_id": "9f1c2a7e",
    "source": "bot",
    "bot_style": "exit_rusher",
    "config_hash": "3b9e0c1d52a7f468",
    "tick": 42,
    "minotaur": [15, 9],
    "idle_ticks": 0,
    "sighting": [15, 13],
    "noise": None,
    "memory": {"v": 1},
}
RESPONSE = {
    "move": "down",
    "mode": "chase",
    "predicted_exit": 0,
    "exit_confidence": None,
    "intercept_cell": None,
    "model_version": "rule-based",
    "memory": {"v": 1},
}


def test_the_appendix_d_example_is_valid():
    assert DecisionRequest.model_validate(REQUEST).tick == 42
    assert DecisionResponse.model_validate(RESPONSE).move == "down"


@pytest.mark.parametrize("forbidden", ["active_exit", "player", "player_position", "exit"])
def test_the_request_rejects_any_unlisted_field(forbidden):
    """FR-G-04: an active exit or the unseen player cannot be sent even by mistake."""
    with pytest.raises(ValidationError):
        DecisionRequest.model_validate({**REQUEST, forbidden: 1})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tick", 0),
        ("tick", True),
        ("tick", "42"),
        ("minotaur", [1, 2, 3]),
        ("minotaur", [1.0, 2]),
        ("idle_ticks", -1),
        ("source", "robot"),
        ("bot_style", None),  # a bot game needs its style
        ("config_hash", "XYZ"),
        ("memory", [1, 2]),
        ("game_id", ""),
    ],
)
def test_the_request_rejects_bad_values(field, value):
    with pytest.raises(ValidationError):
        DecisionRequest.model_validate({**REQUEST, field: value})


@pytest.mark.parametrize("missing", sorted(REQUEST))
def test_every_request_field_is_required(missing):
    with pytest.raises(ValidationError):
        DecisionRequest.model_validate({k: v for k, v in REQUEST.items() if k != missing})


def test_a_human_request_has_no_bot_style():
    assert DecisionRequest.model_validate({**REQUEST, "source": "human", "bot_style": None})
    with pytest.raises(ValidationError):
        DecisionRequest.model_validate({**REQUEST, "source": "human"})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("move", "north"),
        ("mode", "sleep"),
        ("predicted_exit", -1),
        ("exit_confidence", 1.5),
        ("model_version", ""),
        ("memory", None),
        ("memory", {"pad": "x" * MAX_MEMORY_BYTES}),
    ],
)
def test_the_response_rejects_bad_values(field, value):
    with pytest.raises(ValidationError):
        DecisionResponse.model_validate({**RESPONSE, field: value})


def test_the_response_rejects_extra_fields():
    with pytest.raises(ValidationError):
        DecisionResponse.model_validate({**RESPONSE, "player": [1, 1]})
