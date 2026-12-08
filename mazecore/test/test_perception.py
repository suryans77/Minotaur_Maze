"""Line of sight (FR-G-08, FR-G-13) and hearing (FR-G-07). Toy maze in conftest.py."""

from __future__ import annotations

import itertools

import pytest

from mazecore.perception import audible_cells, hears, line_of_sight

# --- sight -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ((1, 3), (7, 3)),  # whole row y=3
        ((1, 1), (1, 5)),  # whole column x=1, through exit 0's safe zone
        ((4, 1), (4, 3)),  # column x=4 through the gap at (4, 2)
        ((1, 1), (7, 1)),  # along the top corridor, starting on an exit
    ],
)
def test_clear_straight_corridor_is_in_sight(toy_level, a, b):
    assert line_of_sight(toy_level.maze, a, b)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ((3, 3), (3, 1)),  # (3, 2) is a wall
        ((3, 5), (3, 1)),  # straight column, blocked in the middle
        ((1, 1), (3, 3)),  # diagonal
        ((1, 3), (4, 1)),  # neither same row nor column
    ],
)
def test_walls_and_off_axis_cells_block_sight(toy_level, a, b):
    assert not line_of_sight(toy_level.maze, a, b)


def test_sight_is_symmetric(toy_level):
    cells = sorted(toy_level.maze.walkable)
    for a, b in itertools.combinations(cells, 2):
        assert line_of_sight(toy_level.maze, a, b) == line_of_sight(toy_level.maze, b, a)


def test_same_cell_is_in_sight(toy_level):
    assert line_of_sight(toy_level.maze, (3, 3), (3, 3))


def test_wall_endpoint_is_never_in_sight(toy_level):
    assert not line_of_sight(toy_level.maze, (3, 3), (3, 2))
    assert not line_of_sight(toy_level.maze, (0, 3), (3, 3))


def test_sight_range_limits_distance(toy_level):
    maze = toy_level.maze
    assert line_of_sight(maze, (1, 3), (7, 3), max_range=6)
    assert not line_of_sight(maze, (1, 3), (7, 3), max_range=5)
    assert line_of_sight(maze, (1, 3), (6, 3), max_range=5)


def test_sight_on_the_real_level_never_crosses_a_wall(level):
    """Every pair the function accepts on the committed maze is a clear corridor."""
    maze = level.maze
    for a in sorted(maze.walkable)[::7]:
        for b in maze.walkable:
            if line_of_sight(maze, a, b):
                xs = range(min(a[0], b[0]), max(a[0], b[0]) + 1)
                ys = range(min(a[1], b[1]), max(a[1], b[1]) + 1)
                assert a[0] == b[0] or a[1] == b[1]
                assert all(maze.is_walkable((x, y)) for x in xs for y in ys)


# --- hearing -----------------------------------------------------------------------------


def test_hearing_uses_walking_distance_not_straight_line(toy_level):
    """(3, 3) and (3, 1) are 2 cells apart in a straight line, but a wall is
    between them: on foot it is 4 moves, via (4, 3), (4, 2), (4, 1)."""
    maze = toy_level.maze
    assert not hears(maze, (3, 3), (3, 1), radius=3)
    assert hears(maze, (3, 3), (3, 1), radius=4)


def test_hearing_radius_is_inclusive(toy_level):
    maze = toy_level.maze
    assert hears(maze, (1, 3), (7, 3), radius=6)
    assert not hears(maze, (1, 3), (7, 3), radius=5)


def test_audible_cells_radius_zero_is_the_origin(toy_level):
    assert audible_cells(toy_level.maze, (3, 3), 0) == {(3, 3)}


def test_hearing_reaches_into_safe_zones(toy_level):
    assert hears(toy_level.maze, (3, 1), (1, 1), radius=2)


def test_through_walls_hearing_uses_straight_line_distance(toy_level):
    """noise.through_walls: (3, 3) and (3, 1) are 2 cells apart in a straight
    line through the wall at (3, 2), but 4 cells apart along the corridors."""
    maze = toy_level.maze
    assert not hears(maze, (3, 3), (3, 1), radius=3)
    assert hears(maze, (3, 3), (3, 1), radius=2, through_walls=True)
    assert not hears(maze, (3, 3), (3, 1), radius=1, through_walls=True)
    # Diagonal: (1, 1) to (4, 5) is 5 cells straight-line, 7 along the corridors.
    assert hears(maze, (1, 1), (4, 5), radius=5, through_walls=True)
    assert not hears(maze, (1, 1), (4, 5), radius=4.9, through_walls=True)
    assert not hears(maze, (1, 1), (4, 5), radius=5)
