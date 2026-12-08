"""Phase 4c settings sweep on the new level: one rule change at a time from the
committed rules; per combination a round-1 model (trained on 600 games per
purposeful style played against the rule-based Minotaur under those rules),
then 1,000 games (seed 600000) against the rule-based and the ML Minotaur.

usage: settings_sweep.py OUT.jsonl WORK_DIR
"""
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import trainer.paths  # noqa: F401

COMBOS = [
    {},
    {"speed": 0.7, "player_speed": 0.71},
    {"speed": 0.9, "player_speed": 0.91},
    {"speed": 0.8, "player_speed": 0.85},
    {"start_radius": 4},
    {"start_radius": 8},
    {"start_radius": None},
    {"hearing_radius": 10},
    {"hearing_radius": 20},
    {"hearing_radius": 25},
    {"through_walls": True},
    {"memory_seconds": 3},
    {"memory_seconds": 8},
    {"sight_range": 8},
]
STYLES = ["exit_rusher", "backtracker"]


def one(args):
    combo, work = args
    from features.predictor import LightGBMExitPredictor
    from mazecore.intercept import InterceptPolicy
    from mazecore.maze import load_level
    from mazecore.policy import RuleBasedPolicy
    from mazecore.settings import load_rule_settings
    from mazecore.spawn import validate_minotaur_starts
    from trainer.config import load_config
    from trainer.harness import InProcessDecider, catch_summary, run_games
    from trainer.simulate import simulate_dataset, with_rules
    from trainer.train import train

    t = time.time()
    level, config = load_level(), load_config()
    rules = with_rules(load_rule_settings(), combo)
    row = {"combo": combo}
    if validate_minotaur_starts(level, rules.min_start_distance, rules.start_radius):
        row["invalid"] = "no Minotaur start for some player start"
        return row
    tag = "-".join(f"{k}{v}" for k, v in combo.items()) or "base"
    out = Path(work) / tag
    rb = RuleBasedPolicy(level, rules)
    ds = simulate_dataset(level, rules, InProcessDecider(rb), purposeful=STYLES,
                          aimless=["right_turner", "random_walker"], games_per_style=600,
                          aimless_games_per_style=100, seed=900000, split_salt="minotaur-exit-v1", test_fraction=0.25)
    train(ds, config, level, rules, out, build="p4c-sweep", commit="explore", log=lambda m: None)
    pred = LightGBMExitPredictor.load(out, level, rules)
    for name, policy in (("rule_based", rb), ("ml", InterceptPolicy(level, rules, pred))):
        s = catch_summary(run_games(level, rules, InProcessDecider(policy), STYLES, 500, 600000))
        row[name] = {"rate": s["catch_rate"], "styles": {k: v["catch_rate"] for k, v in s["styles"].items()},
                     "timeout": s.get("timeout")}
    row["seconds"] = round(time.time() - t, 1)
    return row


if __name__ == "__main__":
    out, work = sys.argv[1], sys.argv[2]
    with Pool(6) as p, open(out, "a") as fh:
        for row in p.imap_unordered(one, [(c, work) for c in COMBOS]):
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            print(json.dumps(row), flush=True)
