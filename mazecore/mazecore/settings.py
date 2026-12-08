"""Game-rule settings from ``config/game.yaml`` (SRS 3, 3.2).

The ``level`` section belongs to ``mazecore.maze``; this module reads the rule
sections. Each section must contain exactly the keys below, so a typo in the
config fails loudly instead of silently falling back to a default.

==========  ========================  =========================================
Section     Key                       Meaning
==========  ========================  =========================================
loop        ``tick_rate``             ticks per second (FR-G-12)
game        ``max_duration_seconds``  time limit; a game still running then is
                                      a ``timeout`` (FR-G-18)
game        ``active_exit``           ``random``: one of the exits, uniformly
                                      at random; ``furthest``: the exit
                                      furthest from the player's start cell by
                                      walkable path, ties to the lowest id
                                      (FR-G-03)
player      ``speed``                 moves per tick, 0 < speed <= 1, at most
                                      two decimals; scheduled like the
                                      Minotaur's, and always greater than
                                      ``minotaur.speed`` (FR-G-06)
player      ``run_speed``             cells per move while running (FR-G-06)
noise       ``hearing_radius``        cells within which a run is heard
                                      (FR-G-07)
noise       ``through_walls``         false: the radius is the shortest
                                      walkable path, so sound follows the
                                      corridors; true: straight-line distance,
                                      so sound passes through walls
minotaur    ``sight_range``           cells along a corridor, null = unlimited
                                      (FR-G-08)
minotaur    ``max_idle_seconds``      longest the Minotaur may stand still
                                      (FR-G-09)
minotaur    ``speed``                 moves per tick, 0 < speed <= 1, at most
                                      two decimals (FR-G-09, SRS 4.2)
minotaur    ``memory_seconds``        how long a sighting or noise counts as
                                      recent (FR-M-03)
minotaur    ``min_start_distance``    fewest moves, by shortest walkable path,
                                      from the player's start to the
                                      Minotaur's (FR-G-20)
minotaur    ``start_radius``          null: the Minotaur may start on any
                                      eligible cell (FR-G-20); a number: only
                                      on one within that many cells, straight
                                      line, of the middle of the maze
==========  ========================  =========================================
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from mazecore.maze import DEFAULT_CONFIG_PATH, SettingsError

SECTIONS: dict[str, frozenset[str]] = {
    "loop": frozenset({"tick_rate"}),
    "game": frozenset({"max_duration_seconds", "active_exit"}),
    "player": frozenset({"speed", "run_speed"}),
    "noise": frozenset({"hearing_radius", "through_walls"}),
    "minotaur": frozenset(
        {"sight_range", "max_idle_seconds", "speed", "memory_seconds", "min_start_distance", "start_radius"}
    ),
}
RANDOM_EXIT, FURTHEST_EXIT = "random", "furthest"
ACTIVE_EXIT_RULES = (RANDOM_EXIT, FURTHEST_EXIT)
SPEED_SCALE = 100  # the speed is counted exactly in hundredths (SRS 4.2, "Minotaur speed")


@dataclass(frozen=True)
class RuleSettings:
    tick_rate: int
    run_speed: int
    hearing_radius: int
    sight_range: int | None
    max_idle_seconds: float
    speed: float
    memory_seconds: float
    min_start_distance: int
    max_duration_seconds: float
    player_speed: float = 1.0
    # The defaults are the Phase 2 rules, so settings built in code without
    # them (test fixtures) keep the original game.
    active_exit: str = RANDOM_EXIT
    through_walls: bool = False
    start_radius: float | None = None

    @property
    def player_speed_hundredths(self) -> int:
        """The player's speed in hundredths of a move per tick (1..100)."""
        return round(self.player_speed * SPEED_SCALE)

    @property
    def max_idle_ticks(self) -> int:
        """FR-G-09 in ticks: the most consecutive ticks the Minotaur may stay put."""
        return round(self.max_idle_seconds * self.tick_rate)

    @property
    def memory_ticks(self) -> int:
        """FR-M-03 in ticks: how long an observation stays recent."""
        return round(self.memory_seconds * self.tick_rate)

    @property
    def max_ticks(self) -> int:
        """FR-G-18 in ticks: the tick on which an unfinished game times out."""
        return round(self.max_duration_seconds * self.tick_rate)

    @property
    def speed_hundredths(self) -> int:
        """The Minotaur speed in hundredths of a move per tick (1..100)."""
        return round(self.speed * SPEED_SCALE)


def _int(value: Any, where: str, minimum: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise SettingsError(f"{where} must be an integer >= {minimum}, got {value!r}")
    return value


def _positive(value: Any, where: str) -> float:
    if not isinstance(value, int | float) or isinstance(value, bool) or value <= 0:
        raise SettingsError(f"{where} must be a positive number, got {value!r}")
    return float(value)


def _speed(value: Any, where: str) -> float:
    """Moves per tick: above 0, at most 1.0, at most two decimals (SRS 4.2)."""
    speed = _positive(value, where)
    if speed > 1 or abs(speed * SPEED_SCALE - round(speed * SPEED_SCALE)) > 1e-9:
        raise SettingsError(f"{where} must be at most 1.0 with at most two decimals, got {speed!r}")
    return speed


def parse_rule_settings(config: Any) -> RuleSettings:
    if not isinstance(config, Mapping):
        raise SettingsError("game config must be a mapping")
    for name, keys in SECTIONS.items():
        section = config.get(name)
        if not isinstance(section, Mapping):
            raise SettingsError(f"game config needs a {name!r} section")
        missing, unknown = keys - set(section), set(section) - keys
        if missing or unknown:
            raise SettingsError(f"{name!r} section: missing {sorted(missing)}, unknown {sorted(unknown)}")

    minotaur = config["minotaur"]
    sight = minotaur["sight_range"]
    speed = _speed(minotaur["speed"], "minotaur.speed")
    player_speed = _speed(config["player"]["speed"], "player.speed")
    if player_speed <= speed:
        raise SettingsError(
            f"player.speed ({player_speed}) must be greater than minotaur.speed ({speed}): "
            "the player is always faster than the Minotaur"
        )
    active_exit = config["game"]["active_exit"]
    if active_exit not in ACTIVE_EXIT_RULES:
        raise SettingsError(f"game.active_exit must be one of {list(ACTIVE_EXIT_RULES)}, got {active_exit!r}")
    through_walls = config["noise"]["through_walls"]
    if not isinstance(through_walls, bool):
        raise SettingsError(f"noise.through_walls must be true or false, got {through_walls!r}")
    start_radius = minotaur["start_radius"]
    if start_radius is not None:
        start_radius = _positive(start_radius, "minotaur.start_radius")

    settings = RuleSettings(
        player_speed=player_speed,
        tick_rate=_int(config["loop"]["tick_rate"], "loop.tick_rate", 1),
        run_speed=_int(config["player"]["run_speed"], "player.run_speed", 1),
        hearing_radius=_int(config["noise"]["hearing_radius"], "noise.hearing_radius", 0),
        sight_range=None if sight is None else _int(sight, "minotaur.sight_range", 1),
        max_idle_seconds=_positive(minotaur["max_idle_seconds"], "minotaur.max_idle_seconds"),
        speed=speed,
        memory_seconds=_positive(minotaur["memory_seconds"], "minotaur.memory_seconds"),
        min_start_distance=_int(minotaur["min_start_distance"], "minotaur.min_start_distance", 1),
        max_duration_seconds=_positive(config["game"]["max_duration_seconds"], "game.max_duration_seconds"),
        active_exit=active_exit,
        through_walls=through_walls,
        start_radius=start_radius,
    )
    for name, ticks in (
        ("minotaur.max_idle_seconds", settings.max_idle_ticks),
        ("minotaur.memory_seconds", settings.memory_ticks),
        ("game.max_duration_seconds", settings.max_ticks),
    ):
        if ticks < 1:
            raise SettingsError(f"{name} is shorter than one tick")
    return settings


def load_rule_settings(path: Path | str = DEFAULT_CONFIG_PATH) -> RuleSettings:
    try:
        config = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SettingsError(f"{path}: invalid YAML: {exc}") from exc
    return parse_rule_settings(config)
