"""The four bots on the committed level, driven offline with the real movement
rules and only the information a welcome/state message carries."""

from __future__ import annotations

import random

import pytest
from mazecore.maze import load_level
from mazecore.movement import Direction, player_path

from simbots.bots import BOTS, PURPOSEFUL, STYLES
from simbots.client import GameResult
from simbots.run import summarise

LEVEL = load_level()


def welcome(start, active_exit) -> dict:
    maze = LEVEL.maze
    return {
        "type": "welcome",
        "maze": {"width": maze.width, "height": maze.height, "grid": list(maze.grid)},
        "exits": [{"id": e.id, "cell": list(e.cell)} for e in maze.exits],
        "active_exit": active_exit,
        "player": list(start),
        "minotaur": None,
    }


def walk(style: str, start, active_exit: int, ticks: int = 450, seed: int = 0, minotaur=None):
    """Simulate a game without a Minotaur; returns the ticks to escape, or None."""
    bot = BOTS[style](welcome(start, active_exit), random.Random(seed))
    here, goal = start, LEVEL.maze.exits[active_exit].cell
    for tick in range(1, ticks + 1):
        direction, running = bot.act({"type": "state", "player": list(here), "minotaur": minotaur})
        if direction is not None:
            path = player_path(LEVEL.maze, here, Direction.parse(direction), 2 if running else 1)
            if goal in path:
                return tick
            here = path[-1] if path else here
    return None


@pytest.mark.parametrize("style", sorted(PURPOSEFUL))
def test_purposeful_bots_reach_the_active_exit_from_every_start(style):
    for start in LEVEL.start_cells:
        for exit_id in range(3):
            assert walk(style, start, exit_id) is not None, (start, exit_id)


def test_purposeful_bots_are_faster_than_aimless_ones():
    def mean_ticks(style):
        times = [walk(style, s, e, seed=i) or 450 for i, s in enumerate(LEVEL.start_cells) for e in range(3)]
        return sum(times) / len(times)

    purposeful = max(mean_ticks(s) for s in PURPOSEFUL)
    aimless = min(mean_ticks(s) for s in set(STYLES) - PURPOSEFUL)
    assert purposeful * 2 < aimless


@pytest.mark.parametrize("style", STYLES)
def test_every_move_is_into_a_walkable_cell(style):
    goal = LEVEL.maze.exits[0].cell
    bot = BOTS[style](welcome(LEVEL.start_cells[0], 0), random.Random(3))
    here = LEVEL.start_cells[0]
    for _ in range(300):
        direction, running = bot.act({"type": "state", "player": list(here), "minotaur": None})
        if here == goal:
            break  # a purposeful bot stops at the exit
        assert direction is not None
        nxt = Direction.parse(direction).step(here)
        assert LEVEL.maze.is_walkable(nxt)
        path = player_path(LEVEL.maze, here, Direction.parse(direction), 2 if running else 1)
        here = path[-1]


def trace(style: str, seed: int, ticks: int = 60) -> list:
    bot = BOTS[style](welcome(LEVEL.start_cells[0], 0), random.Random(seed))
    here, cells = LEVEL.start_cells[0], []
    for _ in range(ticks):
        direction, _ = bot.act({"type": "state", "player": list(here), "minotaur": None})
        here = player_path(LEVEL.maze, here, Direction.parse(direction), 1)[-1]
        cells.append(here)
    return cells


def test_random_walker_depends_on_its_seed():
    assert len({tuple(trace("random_walker", s)) for s in range(5)}) > 1
    assert trace("random_walker", 4) == trace("random_walker", 4)


def test_backtracker_turns_away_from_a_close_minotaur():
    start = LEVEL.start_cells[0]
    rusher = BOTS["exit_rusher"](welcome(start, 0), random.Random(0))
    route, here = [], start
    for _ in range(2):  # two cells along its own route to the exit
        here = Direction.parse(_downhill(rusher, here)).step(here)
        route.append(here)
    bot = BOTS["backtracker"](welcome(start, 0), random.Random(0))
    direction, running = bot.act({"type": "state", "player": list(start), "minotaur": list(route[-1])})
    assert Direction.parse(direction).step(start) != route[0] and running


def _downhill(bot, here) -> str:
    bot.here = here
    return bot.downhill(bot.to_goal)


def test_summary_counts_catch_rates():
    results = [
        GameResult("exit_rusher", "escaped", 50, 5.0, 1000),
        GameResult("exit_rusher", "caught", 80, 8.0, 1000),
        GameResult("random_walker", "timeout", 450, 45.0, 1000),
        GameResult("random_walker", None, error="refused"),
    ]
    summary = summarise(results)
    assert summary["games"] == 4 and summary["complete"] == 3
    rusher = summary["styles"]["exit_rusher"]
    assert rusher["catch_rate"] == 0.5 and rusher["escape_rate"] == 0.5 and rusher["kind"] == "purposeful"
    walker = summary["styles"]["random_walker"]
    assert walker["incomplete"] == 1 and walker["catch_rate"] == 0.0
