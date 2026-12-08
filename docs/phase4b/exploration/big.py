"""Larger evaluation of a few candidate settings: rule-based, ML intercept, ML guard, same seeds."""
import json, sys, time
from multiprocessing import Pool
from pathlib import Path
S = "../docs/phase4b/exploration"
sys.path.insert(0, S)
import trainer.paths  # noqa

CANDS = [
    {"tag": "A", "active_exit": "furthest", "start_radius": 6, "through_walls": False, "speed": 0.6, "player_speed": 0.61},
    {"tag": "B", "active_exit": "furthest", "start_radius": 6, "through_walls": False, "speed": 0.8, "player_speed": 0.81},
    {"tag": "C", "active_exit": "furthest", "start_radius": 6, "through_walls": True, "speed": 0.6, "player_speed": 0.61},
    {"tag": "D", "active_exit": "random", "start_radius": 6, "through_walls": False, "speed": 0.8, "player_speed": 0.81},
    {"tag": "E", "active_exit": "random", "start_radius": 6, "through_walls": False, "speed": 0.6, "player_speed": 0.61},
    {"tag": "F", "active_exit": "furthest", "start_radius": 5, "through_walls": False, "speed": 0.6, "player_speed": 0.61},
    # Reference only: OUTSIDE the "player always faster" rule (walking player slower than the Minotaur).
    {"tag": "X1", "active_exit": "furthest", "start_radius": 6, "through_walls": False, "speed": 0.8, "player_speed": 0.6, "outside_constraint": True},
    {"tag": "X2", "active_exit": "random", "start_radius": 6, "through_walls": False, "speed": 0.8, "player_speed": 0.6, "outside_constraint": True},
]

def one(c):
    import dataclasses
    from mazecore.maze import load_level
    from mazecore.settings import load_rule_settings
    from mazecore.policy import RuleBasedPolicy
    from mazecore.intercept import InterceptPolicy
    from features.predictor import LightGBMExitPredictor
    from trainer.config import load_config
    from trainer.harness import InProcessDecider, run_games, catch_summary
    from trainer.simulate import simulate_dataset, with_rules
    from trainer.train import train
    from trainer.data import save_dataset
    import guard_lib
    c = dict(c); tag = c.pop("tag"); outside = c.pop("outside_constraint", False)
    level = load_level()
    rules = dataclasses.replace(load_rule_settings(), **c) if outside else with_rules(load_rule_settings(), c)
    styles = ["exit_rusher", "backtracker"]
    work = Path(f"artifacts/p4b/big/{tag}"); work.mkdir(parents=True, exist_ok=True)
    ds = simulate_dataset(level, rules, InProcessDecider(RuleBasedPolicy(level, rules)), purposeful=styles,
        aimless=["right_turner", "random_walker"], games_per_style=600, aimless_games_per_style=100,
        seed=900000, split_salt="minotaur-exit-v1", test_fraction=0.25)
    save_dataset(ds, work / "dataset.json.gz")
    train(ds, load_config(), level, rules, work / "model", build="explore", commit="explore", log=lambda m: None)
    pred = LightGBMExitPredictor.load(work / "model", level, rules)
    row = {"tag": tag, "combo": c, "outside_constraint": outside}
    for name, pol in (("rule_based", RuleBasedPolicy(level, rules)), ("ml_intercept", InterceptPolicy(level, rules, pred)),
                      ("ml_guard", guard_lib.GuardPolicy(level, rules, pred))):
        s = catch_summary(run_games(level, rules, InProcessDecider(pol), styles, 500, 600000))
        row[name] = {"rate": s["catch_rate"], "caught": s["caught"], "finished": s["finished"], "timeout": s["timeout"],
                     "styles": {k: v["catch_rate"] for k, v in s["styles"].items()}}
    with open(f"{S}/big.jsonl", "a") as fh:
        fh.write(json.dumps(row) + "\n")
    return tag

if __name__ == "__main__":
    open(f"{S}/big.jsonl", "w").close()
    t = time.time()
    with Pool(6) as p:
        list(p.imap_unordered(one, CANDS))
    print(f"done in {time.time()-t:.0f}s")
    for l in open(f"{S}/big.jsonl"):
        r = json.loads(l)
        print(r["tag"], r["combo"], "OUTSIDE" if r["outside_constraint"] else "")
        for k in ("rule_based", "ml_intercept", "ml_guard"):
            print(f"   {k:13} {r[k]['rate']:.3f} ({r[k]['caught']}/{r[k]['finished']}, timeouts {r[k]['timeout']}) {r[k]['styles']}")
