"""Rule settings in config/game.yaml (SRS 3.2)."""

from __future__ import annotations

import copy

import pytest
import yaml

from app.maze import DEFAULT_CONFIG_PATH, SettingsError
from app.settings import RuleSettings, load_rule_settings, parse_rule_settings


@pytest.fixture
def config() -> dict:
    return copy.deepcopy(yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")))


def test_committed_config_has_the_srs_starting_values():
    assert load_rule_settings() == RuleSettings(
        tick_rate=10,  # FR-G-12
        run_speed=2,  # FR-G-06
        hearing_radius=6,  # FR-G-07
        sight_range=None,  # FR-G-08: the whole straight corridor
        max_idle_seconds=3.0,  # FR-G-09
    )


def test_three_seconds_idle_is_thirty_ticks_at_ten_ticks_per_second():
    assert load_rule_settings().max_idle_ticks == 30


def test_sight_range_may_be_a_number(config):
    config["minotaur"]["sight_range"] = 8
    assert parse_rule_settings(config).sight_range == 8


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("loop", "tick_rate", 0),
        ("loop", "tick_rate", 2.5),
        ("player", "run_speed", 0),
        ("player", "run_speed", True),
        ("noise", "hearing_radius", -1),
        ("minotaur", "sight_range", 0),
        ("minotaur", "sight_range", "far"),
        ("minotaur", "max_idle_seconds", 0),
        ("minotaur", "max_idle_seconds", "3"),
        ("minotaur", "max_idle_seconds", 0.01),  # shorter than one tick
    ],
)
def test_bad_values_are_rejected(config, section, key, value):
    config[section][key] = value
    with pytest.raises(SettingsError):
        parse_rule_settings(config)


@pytest.mark.parametrize("section", ["loop", "player", "noise", "minotaur"])
def test_missing_section_is_rejected(config, section):
    del config[section]
    with pytest.raises(SettingsError, match=section):
        parse_rule_settings(config)


def test_unknown_and_missing_keys_are_rejected(config):
    config["noise"]["hearing_radus"] = 6  # typo
    with pytest.raises(SettingsError, match="hearing_radus"):
        parse_rule_settings(config)
    del config["noise"]["hearing_radus"]
    del config["noise"]["hearing_radius"]
    with pytest.raises(SettingsError, match="hearing_radius"):
        parse_rule_settings(config)


def test_level_loader_still_ignores_the_rule_sections():
    """The level and rule sections share one file; each loader reads its own."""
    from app.maze import load_settings

    assert load_settings().safe_zone_radius == 2
