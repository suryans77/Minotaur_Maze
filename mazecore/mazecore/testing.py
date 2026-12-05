"""Test fixtures shared by the mazecore, game and minotaur test suites.

A small hand-built maze for rule tests, small enough to check every expected
answer by eye. Exits: 0 at (1, 1), 1 at (7, 5). With safe-zone radius 1 the
zones are {(1,1), (2,1), (1,2)} and {(7,5), (6,5), (7,4)}.
"""

from __future__ import annotations

from mazecore.maze import Exit, Level, LevelSettings, Maze, derive_safe_zones
from mazecore.settings import RuleSettings

#        x 012345678
TOY_GRID = (
    "#########",  # y 0
    "#E......#",  # y 1
    "#.##.##.#",  # y 2
    "#.......#",  # y 3
    "#.#.#.#.#",  # y 4
    "#......E#",  # y 5
    "#########",  # y 6
)
TOY_RULES = RuleSettings(
    tick_rate=10,
    run_speed=2,
    hearing_radius=6,
    sight_range=None,
    max_idle_seconds=0.3,
    speed=1.0,
    memory_seconds=0.5,
    min_start_distance=2,
    max_duration_seconds=10.0,
)


def make_toy_level() -> Level:
    maze = Maze(
        name="toy",
        width=len(TOY_GRID[0]),
        height=len(TOY_GRID),
        grid=TOY_GRID,
        exits=(Exit(0, (1, 1)), Exit(1, (7, 5))),
    )
    settings = LevelSettings(
        safe_zone_radius=1, min_start_distance=0, min_route_turns=0, min_route_decisions=0, start_cell_count=2
    )
    return Level(
        maze=maze,
        settings=settings,
        safe_zones=derive_safe_zones(maze, settings),
        start_cells=((3, 3), (5, 3)),
    )
