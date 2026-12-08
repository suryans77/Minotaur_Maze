"""DAgger with aggregation: train one model on the games of rounds 1..K together
(each round's games keep their train/test split; ids get a round prefix), then
score it as rounds.py does.

usage (from model/): aggregate.py ROUNDS_DIR K OUT_DIR
"""
import json
import sys
import time
from pathlib import Path

import trainer.paths  # noqa: F401
from features.predictor import LightGBMExitPredictor
from mazecore.intercept import InterceptPolicy
from mazecore.maze import load_level
from mazecore.settings import load_rule_settings
from trainer.config import load_config
from trainer.data import load_dataset, split
from trainer.evaluate import checkpoint_accuracy, replay
from trainer.train import train

from rounds import score


def main():
    root, k, out = Path(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])
    t = time.time()
    level, rules, config = load_level(), load_rule_settings(), load_config()
    merged = None
    for r in range(1, k + 1):
        ds = load_dataset(root / f"round{r}" / "dataset.json.gz")
        for g in ds["games"]:
            g["game_id"] = f"r{r}-{g['game_id']}"
        if merged is None:
            merged = ds
        else:
            merged["games"] += ds["games"]
    train(merged, config, level, rules, out, build=f"p4c-agg{k}", commit="explore", log=lambda m: None)
    pred = LightGBMExitPredictor.load(out, level, rules)
    last = [g for g in split(merged, "test") if g["game_id"].startswith(f"r{k}-")]
    table = checkpoint_accuracy([replay(g) for g in last], {"model": pred})["model"]
    row = {"aggregate_rounds": k,
           "ml_1000": score(level, rules, InterceptPolicy(level, rules, pred), 500, 500000),
           "fun_60": score(level, rules, InterceptPolicy(level, rules, pred), 30, 400000),
           "exit_acc": {p: table[p]["accuracy"] for p in (10, 30, 50, 70, 90)},
           "seconds": round(time.time() - t, 1)}
    print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
