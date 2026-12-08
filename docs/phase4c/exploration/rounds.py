"""Training rounds (Phase 4c): round k is trained on games played against round
k-1's ML Minotaur (round 1: against the rule-based one), with the committed
policy (mazecore.intercept), then scored.

usage: rounds.py ARTIFACTS_DIR FIRST LAST [RULE_CHANGES_JSON]
"""
import json
import sys
import time
from pathlib import Path

import trainer.paths  # noqa: F401
from features.predictor import LightGBMExitPredictor
from mazecore.intercept import InterceptPolicy
from mazecore.maze import load_level
from mazecore.policy import RuleBasedPolicy
from mazecore.settings import load_rule_settings
from trainer.config import load_config
from trainer.data import save_dataset, split
from trainer.evaluate import checkpoint_accuracy, replay
from trainer.harness import InProcessDecider, catch_summary, run_games
from trainer.simulate import simulate_dataset, with_rules
from trainer.train import train

STYLES = ["exit_rusher", "backtracker"]


def score(level, rules, policy, games, seed):
    s = catch_summary(run_games(level, rules, InProcessDecider(policy), STYLES, games, seed))
    return {"rate": s["catch_rate"], "caught": s["caught"], "finished": s["finished"],
            "styles": {k: v["catch_rate"] for k, v in s["styles"].items()}}


def main():
    root, first, last = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
    changes = json.loads(sys.argv[4]) if len(sys.argv) > 4 else {}
    level, config = load_level(), load_config()
    rules = with_rules(load_rule_settings(), changes)
    for k in range(first, last + 1):
        t = time.time()
        out = root / f"round{k}"
        prev = root / f"round{k - 1}" / "model"
        if k == 1:
            decider = InProcessDecider(RuleBasedPolicy(level, rules))
        else:
            decider = InProcessDecider(InterceptPolicy(level, rules, LightGBMExitPredictor.load(prev, level, rules)))
        ds = simulate_dataset(level, rules, decider, purposeful=STYLES, aimless=["right_turner", "random_walker"],
                              games_per_style=600, aimless_games_per_style=100, seed=900000,
                              split_salt="minotaur-exit-v1", test_fraction=0.25)
        out.mkdir(parents=True, exist_ok=True)
        save_dataset(ds, out / "dataset.json.gz")
        train(ds, config, level, rules, out / "model", build=f"p4c-r{k}", commit="explore", log=lambda m: None)
        pred = LightGBMExitPredictor.load(out / "model", level, rules)
        table = checkpoint_accuracy([replay(g) for g in split(ds, "test")], {"model": pred})["model"]
        row = {"round": k, "rules": changes,
               "ml_1000": score(level, rules, InterceptPolicy(level, rules, pred), 500, 500000),
               "fun_60": score(level, rules, InterceptPolicy(level, rules, pred), 30, 400000),
               "exit_acc": {p: table[p]["accuracy"] for p in (10, 30, 50, 70, 90)},
               "seconds": round(time.time() - t, 1)}
        if k == first:
            row["rule_based_1000"] = score(level, rules, RuleBasedPolicy(level, rules), 500, 500000)
        (out / "round.json").write_text(json.dumps(row, indent=1))
        print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
