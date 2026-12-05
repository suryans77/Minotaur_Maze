"""Rule settings in config/game.yaml (SRS 3.2)."""

from __future__ import annotations

import copy

import pytest
import yaml

from mazecore.maze import DEFAULT_CONFIG_PATH, SettingsError
from mazecore.settings import RuleSettings, load_rule_settings, parse_rule_settings


@pytest.fixture
def config() -> dict:
    return copy.deepcopy(yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")))


def test_committed_config_has_the_srs_starting_values():
    assert load_rule_settings() == RuleSettings(
        tick_rate=10,  # FR-G-12
        run_speed=2,  # FR-G-06
        hearing_radius=15,  # FR-G-07, raised after playtests
        sight_range=None,  # FR-G-08: the whole straight corridor
        max_idle_seconds=3.0,  # FR-G-09
        speed=0.6,  # SRS 3.2: the player's speed; below 1.0 so the CR-11 demo can raise it
        memory_seconds=5.0,  # FR-M-03
        min_start_distance=15,  # FR-G-20
        max_duration_seconds=45.0,  # FR-G-18
        player_speed=0.6,  # FR-G-06: 6 cells/s walking
    )


def test_three_seconds_idle_is_thirty_ticks_at_ten_ticks_per_second():
    assert load_rule_settings().max_idle_ticks == 30


def test_durations_in_ticks():
    rules = load_rule_settings()
    assert rules.memory_ticks == 50
    assert rules.max_ticks == 450
    assert rules.speed_hundredths == rules.player_speed_hundredths == 60


@pytest.mark.parametrize("speed", [1, 1.0, 0.5, 0.01, 0.35])
def test_speed_accepts_up_to_one_with_two_decimals(config, speed):
    config["minotaur"]["speed"] = speed
    assert parse_rule_settings(config).speed == speed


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
        ("player", "speed", 0),
        ("player", "speed", 1.2),
        ("player", "speed", 0.333),
        ("minotaur", "speed", 0),
        ("minotaur", "speed", 1.5),  # one move per decision (SRS 4.2)
        ("minotaur", "speed", 0.825),  # more than two decimals
        ("minotaur", "speed", "fast"),
        ("minotaur", "memory_seconds", 0),
        ("minotaur", "memory_seconds", 0.01),
        ("minotaur", "min_start_distance", 0),
        ("minotaur", "min_start_distance", 2.5),
        ("game", "max_duration_seconds", 0),
        ("game", "max_duration_seconds", None),
    ],
)
def test_bad_values_are_rejected(config, section, key, value):
    config[section][key] = value
    with pytest.raises(SettingsError):
        parse_rule_settings(config)


@pytest.mark.parametrize("section", ["loop", "game", "player", "noise", "minotaur"])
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
    from mazecore.maze import load_settings

    assert load_settings().safe_zone_radius == 2
