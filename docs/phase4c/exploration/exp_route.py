"""Phase 4c experiment: on the committed (new) level, train the exit model on
simulated games, train a route (approach) model, compare route accuracy with the
canonical shortest-route assumption, and measure catch rates.

usage: exp_route.py WORK_DIR EVAL_GAMES_PER_STYLE [DATA_MODEL_DIR]
"""
import json
import sys
import time
from collections import Counter
from pathlib import Path

import trainer.paths  # noqa: F401
from features.predictor import LightGBMExitPredictor
from features.replay import checkpoint_tick
from mazecore.intercept import InterceptPolicy
from mazecore.maze import load_level
from mazecore.policy import RuleBasedPolicy
from mazecore.settings import load_rule_settings
from trainer.config import load_config
from trainer.data import load_dataset, save_dataset, split
from trainer.evaluate import replay
from trainer.harness import InProcessDecider, catch_summary, run_games
from trainer.simulate import simulate_dataset
from trainer.train import train

import route_lib as R

STYLES = ["exit_rusher", "backtracker"]


def log(*a):
    print(*a, flush=True)


def main():
    work = Path(sys.argv[1]); work.mkdir(parents=True, exist_ok=True)
    eval_games = int(sys.argv[2])
    data_model = sys.argv[3] if len(sys.argv) > 3 else None
    level, rules, config = load_level(), load_rule_settings(), load_config()
    t = time.time()
    ds_path = work / "dataset.json.gz"
    if ds_path.exists():
        ds = load_dataset(ds_path)
    else:
        if data_model:
            decider = InProcessDecider(InterceptPolicy(level, rules, LightGBMExitPredictor.load(data_model, level, rules)))
        else:
            decider = InProcessDecider(RuleBasedPolicy(level, rules))
        ds = simulate_dataset(level, rules, decider, purposeful=STYLES, aimless=["right_turner", "random_walker"],
                              games_per_style=600, aimless_games_per_style=100, seed=900000,
                              split_salt="minotaur-exit-v1", test_fraction=0.25)
        save_dataset(ds, ds_path)
    log("data", round(time.time() - t, 1))
    if not (work / "model" / "model.txt").exists():
        train(ds, config, level, rules, work / "model", build="p4c-explore", commit="explore", log=log)
    exit_pred = LightGBMExitPredictor.load(work / "model", level, rules)

    ap = R.Approaches(level)
    log("approaches", {e: list(c) for e, c in ap.cells.items()}, "prior", ap.prior)
    ext = R.RouteExtractor(level, rules, ap)
    train_games, test_games = split(ds, "train"), split(ds, "test")
    labels = Counter((g["active_exit"], R.route_label(g, ap)) for g in train_games)
    log("route labels (exit, approach):", sorted(labels.items(), key=str))
    booster = R.train_route(train_games, ext, replay)

    # Route accuracy on held-out games at checkpoints, given the true exit.
    import numpy as np
    acc = {k: Counter() for k in ("canonical", "model", "prior")}
    n = Counter()
    for game in test_games:
        label = R.route_label(game, ap)
        if label is None:
            continue
        rg = replay(game)
        e = rg.active_exit
        for pct in range(10, 101, 10):
            tick = checkpoint_tick(pct, rg.ticks)
            track, tk, mino = rg.question(tick)
            k = len(ap.cells[e])
            if track:
                canon = ext.canon_entry(track[-1].cell, e)
            else:
                canon = max(range(k), key=lambda j: (ap.prior[e][j], -j))
            prior = max(range(k), key=lambda j: (ap.prior[e][j], -j))
            p = booster.predict(np.asarray([ext.extract(track, tk, mino, e)]), num_threads=1)[0]
            model = max(range(k), key=lambda j: (p[j], -j))
            n[pct] += 1
            acc["canonical"][pct] += canon == label
            acc["model"][pct] += model == label
            acc["prior"][pct] += prior == label
    table = {k: {pct: round(100 * v[pct] / n[pct], 1) for pct in sorted(n)} for k, v in acc.items()}
    log("route accuracy at checkpoints (true exit given):", json.dumps(table))

    out = {"route_accuracy": table}
    policies = {
        "rule_based": RuleBasedPolicy(level, rules),
        "ml_guard": InterceptPolicy(level, rules, exit_pred),
        "ml_route_canonical": R.RoutePolicy(level, rules, R.RoutePredictor(exit_pred, None, ext)),
        "ml_route_model": R.RoutePolicy(level, rules, R.RoutePredictor(exit_pred, booster, ext)),
    }
    for name, policy in policies.items():
        t = time.time()
        s = catch_summary(run_games(level, rules, InProcessDecider(policy), STYLES, eval_games, 500000))
        out[name] = {"catch_rate": s["catch_rate"], "caught": s["caught"], "finished": s["finished"],
                     "styles": {k: v["catch_rate"] for k, v in s["styles"].items()}}
        log(name, out[name], round(time.time() - t, 1), "s")
    (work / "result.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
