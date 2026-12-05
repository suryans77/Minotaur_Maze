from __future__ import annotations

import copy
import json

import pytest

from mazecore.maze import DEFAULT_MAZE_PATH, Level, LevelSettings, load_level, load_settings
from mazecore.settings import RuleSettings, load_rule_settings
from mazecore.testing import make_toy_level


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


@pytest.fixture(scope="session")
def rules() -> RuleSettings:
    """The committed rule settings from config/game.yaml."""
    return load_rule_settings()
