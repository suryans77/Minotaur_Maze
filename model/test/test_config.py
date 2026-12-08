"""model/config.yaml validation (FR-M-08)."""

from __future__ import annotations

import copy

import pytest

from trainer.config import ConfigError, load_config, validate


def test_the_repository_config_is_valid():
    cfg = load_config()
    assert cfg["data"]["window_days"] == 7  # FR-M-07 default
    assert set(cfg["data"]["purposeful_styles"]) == {"exit_rusher", "backtracker"}
    assert set(cfg["data"]["aimless_styles"]) == {"right_turner", "random_walker"}
    assert cfg["gates"]["quality"]["checkpoint"] == 50
    assert cfg["gates"]["latency"]["p95_ms"] == 20
    fun = cfg["gates"]["fun"]
    assert fun["games_per_style"] * len(fun["styles"]) > 50
    assert (fun["min_catch_rate"], fun["max_catch_rate"]) == (0.40, 0.60)
    assert cfg["fun_check"]["games_per_style"] * len(cfg["fun_check"]["styles"]) == 30  # FR-D-23
    assert cfg["sweep"]["games_per_combination"] == 200 and 2 <= len(cfg["sweep"]["combinations"]) <= 3
    # Phase 4b: the player is always faster, in every sweep combination too.
    assert all(c["player_speed"] > c["speed"] for c in cfg["sweep"]["combinations"])
    assert cfg["simulate"]["seed"] == 900000


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda c: c["data"].update(typo=1), "unknown"),
        (lambda c: c["data"].update(purposeful_styles=["exit_rusher", "random_walker"]), "purposeful"),
        (lambda c: c["data"].update(window_days=0), "window_days"),
        (lambda c: c["gates"]["fun"].update(games_per_style=25), "more than 50"),
        (lambda c: c["gates"]["fun"].update(styles=["exit_rusher", "right_turner"]), "purposeful"),
        (lambda c: c["sweep"].update(combinations=[{"speed": 0.6, "sight_range": None}]), "2-3"),
        (
            lambda c: c["sweep"].update(combinations=[{"speed": 0.6, "sight_range": None, "hearing": 3}] * 2),
            "player_speed",
        ),
        (lambda c: c["simulate"].update(seed=400010), "overlap the gates.fun seeds"),
        (lambda c: c["simulate"].update(seed=500100), "overlap the ablation seeds"),
        (lambda c: c["simulate"].update(seed=599990), "overlap the sweep seeds"),
        (lambda c: c.pop("simulate"), "top-level"),
        (lambda c: c["training"]["hyperparameters"].update(num_class=2), "3-class"),
        (lambda c: c["fun_check"].update(min_catch_rate=0.7), "min_catch_rate"),
    ],
)
def test_bad_configs_are_refused(change, message):
    cfg = copy.deepcopy(load_config())
    change(cfg)
    with pytest.raises(ConfigError, match=message):
        validate(cfg)
