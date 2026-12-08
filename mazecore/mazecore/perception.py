"""Line of sight and hearing (FR-G-07, FR-G-08, FR-G-13).

Sight: two cells see each other when they are in the same row or column and
every cell from one to the other is walkable, so sight runs only along an
unobstructed straight corridor. It is symmetric, so the same test decides
whether the Minotaur sees the player and whether the player sees the
Minotaur. Safe zones do not block sight. ``max_range`` (cells) limits it;
``None`` means the whole corridor.

Hearing: a running player is heard when the Minotaur is within ``radius``
cells. With ``through_walls`` false (the Phase 2 rule) that is the shortest
walkable path, the distance used everywhere else in the game
(``mazecore.maze``): sound follows the corridors. With ``through_walls`` true
(``noise.through_walls``) it is the straight-line distance between the two
cells: sound passes through walls.
"""

from __future__ import annotations

import math

from mazecore import graph as g
from mazecore.maze import Cell, Maze


def line_of_sight(maze: Maze, a: Cell, b: Cell, max_range: int | None = None) -> bool:
    if not (maze.is_walkable(a) and maze.is_walkable(b)):
        return False
    if a == b:
        return True
    (ax, ay), (bx, by) = a, b
    if ax != bx and ay != by:
        return False
    if max_range is not None and abs(ax - bx) + abs(ay - by) > max_range:
        return False
    dx, dy = (bx > ax) - (bx < ax), (by > ay) - (by < ay)
    cell = a
    while cell != b:
        cell = (cell[0] + dx, cell[1] + dy)
        if not maze.is_walkable(cell):
            return False
    return True


def audible_cells(maze: Maze, origin: Cell, radius: int) -> set[Cell]:
    """Every cell within ``radius`` walkable steps of a noise at ``origin``."""
    return g.ball(maze.graph, origin, radius)


def hears(maze: Maze, noise_at: Cell, listener: Cell, radius: int, through_walls: bool = False) -> bool:
    if through_walls:
        return math.dist(noise_at, listener) <= radius
    return listener in audible_cells(maze, noise_at, radius)
