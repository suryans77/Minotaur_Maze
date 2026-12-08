"""``model/config.yaml``: features, hyperparameters, data window and gates (FR-M-08).

Every section must contain exactly the keys below, so a typo fails loudly
instead of silently falling back to a default (the same rule as
``config/game.yaml``). LightGBM ``hyperparameters`` are passed through as
given; the trainer itself checks the few it depends on.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from trainer.paths import REPO_ROOT

CONFIG_PATH = REPO_ROOT / "model" / "config.yaml"

SCHEMA: dict[str, frozenset[str]] = {
    "data": frozenset(
        {
            "window_days",
            "indices",
            "purposeful_styles",
            "aimless_styles",
            "require_manifest",
            "runs",
            "exclusions",
            "min_games",
            "test_fraction",
            "split_salt",
        }
    ),
    "features": frozenset({"schema_version"}),
    "training": frozenset({"weight_games_equally", "num_boost_round", "hyperparameters"}),
    "gates": frozenset({"quality", "fun", "latency"}),
    "gates.quality": frozenset({"checkpoint"}),
    "gates.fun": frozenset({"games_per_style", "styles", "seed", "min_catch_rate", "max_catch_rate"}),
    "gates.latency": frozenset({"p95_ms", "requests", "games"}),
    "ablation": frozenset({"games_per_style", "styles", "seed"}),
    "sweep": frozenset({"games_per_combination", "styles", "seed", "combinations"}),
    "fun_check": frozenset({"games_per_style", "styles", "seed", "min_catch_rate", "max_catch_rate"}),
    "simulate": frozenset({"games_per_style", "aimless_games_per_style", "seed"}),
}
SWEEP_KEYS = frozenset({"speed", "sight_range"})
SWEEP_OPTIONAL = frozenset({"player_speed"})


def seed_range(section: dict[str, Any], games: int) -> range:
    return range(section["seed"], section["seed"] + games)


class ConfigError(ValueError):
    pass


def _section(config: dict[str, Any], dotted: str) -> dict[str, Any]:
    node: Any = config
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            raise ConfigError(f"model config needs a {dotted!r} section")
        node = node[part]
    if not isinstance(node, dict):
        raise ConfigError(f"{dotted!r} must be a mapping")
    return node


def validate(config: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise ConfigError("model config must be a mapping")
    top = {name for name in SCHEMA if "." not in name}
    if set(config) != top:
        raise ConfigError(f"top-level sections must be {sorted(top)}, got {sorted(config)}")
    for dotted, keys in SCHEMA.items():
        section = _section(config, dotted)
        missing, unknown = keys - set(section), set(section) - keys
        if missing or unknown:
            raise ConfigError(f"{dotted!r}: missing {sorted(missing)}, unknown {sorted(unknown)}")

    data = config["data"]
    if not (isinstance(data["window_days"], int | float) and data["window_days"] > 0):
        raise ConfigError("data.window_days must be a positive number")
    if not 0 < data["test_fraction"] < 1:
        raise ConfigError("data.test_fraction must be between 0 and 1")
    overlap = set(data["purposeful_styles"]) & set(data["aimless_styles"])
    if overlap:
        raise ConfigError(f"a style cannot be both purposeful and aimless: {sorted(overlap)}")
    if set(data["purposeful_styles"]) - {"exit_rusher", "backtracker"}:
        raise ConfigError("FR-M-06: only exit_rusher and backtracker are purposeful (training) styles")
    params = config["training"]["hyperparameters"]
    if params.get("objective") != "multiclass" or params.get("num_class") != 3:
        raise ConfigError("the exit predictor is a 3-class LightGBM classifier (objective multiclass, num_class 3)")
    for name in ("gates.fun", "fun_check"):
        section = _section(config, name)
        if not 0 <= section["min_catch_rate"] < section["max_catch_rate"] <= 1:
            raise ConfigError(f"{name}: need 0 <= min_catch_rate < max_catch_rate <= 1")
    fun = config["gates"]["fun"]
    if fun["games_per_style"] * len(fun["styles"]) <= 50:
        raise ConfigError("FR-M-11: the fun gate plays more than 50 games")
    if set(fun["styles"]) - set(data["purposeful_styles"]):
        raise ConfigError("the fun gate's catch-rate band is measured against the purposeful bots")
    combos = config["sweep"]["combinations"]
    if not (isinstance(combos, list) and 2 <= len(combos) <= 3):
        raise ConfigError("FR-M-20: the sweep has 2-3 combinations")
    for combo in combos:
        if not isinstance(combo, dict) or not SWEEP_KEYS <= set(combo) <= SWEEP_KEYS | SWEEP_OPTIONAL:
            raise ConfigError("each sweep combination is {speed, sight_range}, optionally with player_speed")
    # Simulated training games must never share a seed (and so a game id) with
    # a game the gates, the ablation or the sweep score the model on.
    sim = config["simulate"]
    sim_games = (
        len(data["purposeful_styles"]) * sim["games_per_style"]
        + len(data["aimless_styles"]) * sim["aimless_games_per_style"]
    )
    training = seed_range(sim, sim_games)
    scored = {
        "gates.fun": seed_range(fun, fun["games_per_style"] * len(fun["styles"])),
        "ablation": seed_range(
            config["ablation"], config["ablation"]["games_per_style"] * len(config["ablation"]["styles"])
        ),
        "sweep": seed_range(config["sweep"], config["sweep"]["games_per_combination"]),
        "fun_check": seed_range(
            config["fun_check"], config["fun_check"]["games_per_style"] * len(config["fun_check"]["styles"])
        ),
    }
    for name, seeds in scored.items():
        if training.start < seeds.stop and seeds.start < training.stop:
            raise ConfigError(f"simulate seeds {training.start}..{training.stop - 1} overlap the {name} seeds")
    return config


def load_config(path: Path | str = CONFIG_PATH) -> dict[str, Any]:
    return validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
