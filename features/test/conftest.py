from __future__ import annotations

import pytest
from mazecore.maze import Level, load_level
from mazecore.settings import RuleSettings, load_rule_settings


@pytest.fixture(scope="session")
def level() -> Level:
    return load_level()


@pytest.fixture(scope="session")
def rules() -> RuleSettings:
    return load_rule_settings()
