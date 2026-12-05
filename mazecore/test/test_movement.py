"""Movement and wall collision (FR-G-05, FR-G-06, FR-G-09, NFR-09). Toy maze in conftest.py."""

from __future__ import annotations

import pytest

from mazecore.movement import (
    Direction,
    IllegalMove,
    InvalidInput,
    PlayerInput,
    minotaur_destination,
    player_path,
)

UP, RIGHT, DOWN, LEFT = Direction.UP, Direction.RIGHT, Direction.DOWN, Direction.LEFT


# --- input ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "direction"), [("up", UP), ("right", RIGHT), ("down", DOWN), ("left", LEFT)]
)
def test_direction_parse(text, direction):
    assert Direction.parse(text) is direction


@pytest.mark.parametrize("bad", ["UP", "north", "", " up", None, 1, ["up"], {"dir": "up"}])
def test_direction_parse_rejects_anything_else(bad):
    with pytest.raises(InvalidInput):
        Direction.parse(bad)


@pytest.mark.parametrize("kwargs", [{"direction": "up"}, {"running": 1}, {"running": "yes"}])
def test_player_input_rejects_wrong_types(kwargs):
    with pytest.raises(InvalidInput):
        PlayerInput(**kwargs)


def test_direction_steps_follow_the_grid_convention():
    """y grows southwards (levels/README.md)."""
    assert UP.step((3, 3)) == (3, 2)
    assert DOWN.step((3, 3)) == (3, 4)
    assert LEFT.step((3, 3)) == (2, 3)
    assert RIGHT.step((3, 3)) == (4, 3)


# --- player ----------------------------------------------------------------------------


def test_walk_moves_one_cell(toy_level):
    assert player_path(toy_level.maze, (3, 3), RIGHT, 1) == ((4, 3),)


def test_run_moves_two_cells(toy_level):
    assert player_path(toy_level.maze, (3, 3), RIGHT, 2) == ((4, 3), (5, 3))
    assert player_path(toy_level.maze, (4, 3), UP, 2) == ((4, 2), (4, 1))


def test_walking_into_a_wall_stays_put(toy_level):
    assert player_path(toy_level.maze, (3, 3), UP, 1) == ()


def test_run_stops_at_a_wall_and_never_jumps_it(toy_level):
    assert player_path(toy_level.maze, (6, 3), RIGHT, 2) == ((7, 3),)  # (8, 3) is the border
    assert player_path(toy_level.maze, (3, 3), DOWN, 2) == ((3, 4), (3, 5))
    # (2, 3) -> (2, 4) is a wall; a 2-cell run must not land on (2, 5) beyond it.
    assert player_path(toy_level.maze, (2, 3), DOWN, 2) == ()


def test_standing_still_has_no_path(toy_level):
    assert player_path(toy_level.maze, (3, 3), None, 2) == ()


def test_player_may_enter_exits_and_safe_zones(toy_level):
    assert player_path(toy_level.maze, (3, 1), LEFT, 2) == ((2, 1), (1, 1))


# --- Minotaur ------------------------------------------------------------------------------


def test_minotaur_moves_one_cell(toy_level):
    assert minotaur_destination(toy_level, (3, 3), RIGHT, 0, 3) == (4, 3)


def test_minotaur_cannot_enter_a_wall(toy_level):
    with pytest.raises(IllegalMove, match="wall"):
        minotaur_destination(toy_level, (3, 3), UP, 0, 3)


@pytest.mark.parametrize(
    ("position", "move"), [((5, 5), RIGHT), ((7, 3), DOWN), ((3, 1), LEFT), ((1, 3), UP)]
)
def test_minotaur_cannot_enter_a_safe_zone(toy_level, position, move):
    """FR-G-05."""
    with pytest.raises(IllegalMove, match="safe zone"):
        minotaur_destination(toy_level, position, move, 0, 3)


def test_minotaur_may_stay_until_the_idle_limit(toy_level):
    """FR-G-09: with a limit of 3 ticks, staying is legal after 0, 1 and 2 idle ticks only."""
    for idle in range(3):
        assert minotaur_destination(toy_level, (3, 3), None, idle, 3) == (3, 3)
    with pytest.raises(IllegalMove, match="still"):
        minotaur_destination(toy_level, (3, 3), None, 3, 3)


def test_minotaur_move_must_be_a_direction(toy_level):
    with pytest.raises(IllegalMove):
        minotaur_destination(toy_level, (3, 3), "right", 0, 3)
