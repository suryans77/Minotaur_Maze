"""Movement on the maze grid (FR-G-05, FR-G-06, FR-G-09, NFR-09).

Moves are one cell north, east, south or west; ``(x, y)`` with ``y`` growing
southwards, as in ``mazecore.maze``. Walls block movement; every non-wall cell,
exits included, can be entered.

* The player walks 1 cell per tick, or runs ``run_speed`` cells per tick in
  one direction. A run is taken one cell at a time and stops at the first
  wall, so it never jumps a wall: running into a wall after one cell moves
  one cell.
* The Minotaur moves at most one cell per tick, never into a wall or a safe
  zone, and may not stay still for more than ``max_idle_ticks`` ticks in a row.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from mazecore.maze import Cell, Level, Maze

WALK_SPEED = 1  # FR-G-06: one cell per tick


class InvalidInput(ValueError):
    """A client sent something that is not a valid move (NFR-09)."""


class IllegalMove(ValueError):
    """A Minotaur move that the rules do not allow."""


class Direction(Enum):
    UP = (0, -1)
    RIGHT = (1, 0)
    DOWN = (0, 1)
    LEFT = (-1, 0)

    def step(self, cell: Cell) -> Cell:
        dx, dy = self.value
        return (cell[0] + dx, cell[1] + dy)

    @classmethod
    def parse(cls, value: object) -> Direction:
        """Strictly parse ``"up"``, ``"right"``, ``"down"`` or ``"left"``."""
        if isinstance(value, str):
            for direction in cls:
                if direction.name.lower() == value:
                    return direction
        raise InvalidInput(f"direction must be one of up, right, down, left; got {value!r}")


@dataclass(frozen=True)
class PlayerInput:
    """One tick of player input: a direction (``None`` to stay) and whether Shift is held."""

    direction: Direction | None = None
    running: bool = False

    def __post_init__(self) -> None:
        if self.direction is not None and not isinstance(self.direction, Direction):
            raise InvalidInput(f"direction must be a Direction or None, got {self.direction!r}")
        if not isinstance(self.running, bool):
            raise InvalidInput(f"running must be a bool, got {self.running!r}")


def player_path(maze: Maze, start: Cell, direction: Direction | None, cells: int) -> tuple[Cell, ...]:
    """The cells entered, in order, moving up to ``cells`` cells from ``start``.
    Stops before the first wall. Empty when standing still or facing a wall."""
    if direction is None:
        return ()
    path: list[Cell] = []
    here = start
    for _ in range(cells):
        nxt = direction.step(here)
        if not maze.is_walkable(nxt):
            break
        path.append(nxt)
        here = nxt
    return tuple(path)


def minotaur_destination(
    level: Level, position: Cell, move: Direction | None, idle_ticks: int, max_idle: int
) -> Cell:
    """Where a Minotaur move leads, or ``IllegalMove``.

    ``move`` is ``None`` to stay. ``idle_ticks`` is how many ticks in a row
    the Minotaur has already stayed still.
    """
    if move is None:
        if idle_ticks >= max_idle:
            raise IllegalMove(f"the Minotaur has stood still for {idle_ticks} ticks; the limit is {max_idle}")
        return position
    if not isinstance(move, Direction):
        raise IllegalMove(f"move must be a Direction or None, got {move!r}")
    target = move.step(position)
    if not level.maze.is_walkable(target):
        raise IllegalMove(f"{list(target)} is a wall")
    if target in level.all_safe_cells:
        raise IllegalMove(f"{list(target)} is inside a safe zone")
    return target
