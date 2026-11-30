"""Game-rule settings from ``config/game.yaml`` (SRS 3, 3.2).

The ``level`` section belongs to ``app.maze``; this module reads the rule
sections. Each section must contain exactly the keys below, so a typo in the
config fails loudly instead of silently falling back to a default.

==========  ====================  ============================================
Section     Key                   Meaning
==========  ====================  ============================================
loop        ``tick_rate``         ticks per second (FR-G-12)
player      ``run_speed``         cells per tick while running (FR-G-06)
noise       ``hearing_radius``    walking-path cells a run is heard (FR-G-07)
minotaur    ``sight_range``       cells along a corridor, null = unlimited
                                  (FR-G-08)
minotaur    ``max_idle_seconds``  longest the Minotaur may stand still
                                  (FR-G-09)
==========  ====================  ============================================
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from app.maze import DEFAULT_CONFIG_PATH, SettingsError

SECTIONS: dict[str, frozenset[str]] = {
    "loop": frozenset({"tick_rate"}),
    "player": frozenset({"run_speed"}),
    "noise": frozenset({"hearing_radius"}),
    "minotaur": frozenset({"sight_range", "max_idle_seconds"}),
}


@dataclass(frozen=True)
class RuleSettings:
    tick_rate: int
    run_speed: int
    hearing_radius: int
    sight_range: int | None
    max_idle_seconds: float

    @property
    def max_idle_ticks(self) -> int:
        """FR-G-09 in ticks: the most consecutive ticks the Minotaur may stay put."""
        return round(self.max_idle_seconds * self.tick_rate)


def _int(value: Any, where: str, minimum: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise SettingsError(f"{where} must be an integer >= {minimum}, got {value!r}")
    return value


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
    idle = minotaur["max_idle_seconds"]
    if not isinstance(idle, int | float) or isinstance(idle, bool) or idle <= 0:
        raise SettingsError(f"minotaur.max_idle_seconds must be a positive number, got {idle!r}")

    settings = RuleSettings(
        tick_rate=_int(config["loop"]["tick_rate"], "loop.tick_rate", 1),
        run_speed=_int(config["player"]["run_speed"], "player.run_speed", 1),
        hearing_radius=_int(config["noise"]["hearing_radius"], "noise.hearing_radius", 0),
        sight_range=None if sight is None else _int(sight, "minotaur.sight_range", 1),
        max_idle_seconds=float(idle),
    )
    if settings.max_idle_ticks < 1:
        raise SettingsError("minotaur.max_idle_seconds is shorter than one tick")
    return settings


def load_rule_settings(path: Path | str = DEFAULT_CONFIG_PATH) -> RuleSettings:
    try:
        config = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SettingsError(f"{path}: invalid YAML: {exc}") from exc
    return parse_rule_settings(config)
