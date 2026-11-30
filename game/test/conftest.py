from __future__ import annotations

import copy
import json

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.maze import (
    DEFAULT_MAZE_PATH,
    Exit,
    Level,
    LevelSettings,
    Maze,
    derive_safe_zones,
    load_level,
    load_settings,
)
from app.settings import RuleSettings

# A small hand-built maze for rule tests, small enough to check every expected
# answer by eye. Exits: 0 at (1, 1), 1 at (7, 5). With safe-zone radius 1 the
# zones are {(1,1), (2,1), (1,2)} and {(7,5), (6,5), (7,4)}.
#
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
TOY_RULES = RuleSettings(tick_rate=10, run_speed=2, hearing_radius=6, sight_range=None, max_idle_seconds=0.3)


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


@pytest.fixture(scope="session")
def toy_level() -> Level:
    return make_toy_level()


@pytest.fixture(scope="session")
def _maze_data() -> dict:
    return json.loads(DEFAULT_MAZE_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def maze_data(_maze_data: dict) -> dict:
    """A private, mutable copy of the committed maze file's JSON."""
    return copy.deepcopy(_maze_data)


@pytest.fixture(scope="session")
def settings() -> LevelSettings:
    """The committed settings from config/game.yaml."""
    return load_settings()


@pytest.fixture(scope="session")
def level() -> Level:
    """The committed maze and settings, loaded with full validation."""
    return load_level()


@pytest.fixture
def client():
    app = create_app()
    with TestClient(app) as test_client:  # runs startup and shutdown
        yield test_client
