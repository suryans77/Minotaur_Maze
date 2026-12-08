"""Catch rates of policy variants with one trained exit model.

usage: exp_variants.py MODEL_DIR GAMES_PER_STYLE SEED variant [variant ...]
"""
import json
import sys
import time
from multiprocessing import Pool

import trainer.paths  # noqa: F401


def build(name, level, rules, pred):
    from mazecore.intercept import InterceptPolicy
    from mazecore.policy import RuleBasedPolicy
    import policy_variants as V
    if name == "rule_based":
        return RuleBasedPolicy(level, rules)
    if name == "path":  # the committed mazecore.intercept (Phase 4c)
        return InterceptPolicy(level, rules, pred)
    if name.startswith("share"):
        # share[-a<alpha*10>][-u]
        import plan_variants as P
        kw = {}
        for part in name.split("-")[1:]:
            if part.startswith("a"):
                kw["alpha"] = int(part[1:]) / 10
            if part == "u":
                kw["only_untracked"] = True
        return P.StartShare(level, rules, pred, **kw)
    if name == "guard4b":
        return V.Guard4b(level, rules, pred)
    if name == "guard":
        return InterceptPolicy(level, rules, pred)
    if name.startswith("avoid"):
        # avoid[-r<radius>][-d<danger>]
        kw = {}
        for part in name.split("-")[1:]:
            kw["avoid" if part[0] == "r" else "danger"] = int(part[1:])
        return V.AvoidPolicy(level, rules, pred, **kw)
    if name.startswith("plan"):
        # plan-<uniform|ml>[-noelim][-s<slack>]
        import plan_variants as P
        parts = name.split("-")
        kw = {"weights": parts[1], "eliminate": "noelim" not in parts}
        cls = P.MeetPlanPolicy if "meet" in parts else P.PlanPolicy
        for p in parts[2:]:
            if p.startswith("s"):
                kw["slack"] = int(p[1:])
        return cls(level, rules, pred, **kw)
    raise ValueError(name)


def one(args):
    model_dir, games, seed, name = args
    from features.predictor import LightGBMExitPredictor
    from mazecore.maze import load_level
    from mazecore.settings import load_rule_settings
    from trainer.harness import InProcessDecider, catch_summary, run_games
    level, rules = load_level(), load_rule_settings()
    pred = LightGBMExitPredictor.load(model_dir, level, rules)
    t = time.time()
    s = catch_summary(run_games(level, rules, InProcessDecider(build(name, level, rules, pred)),
                                ["exit_rusher", "backtracker"], games, seed))
    return {"variant": name, "catch_rate": s["catch_rate"], "caught": s["caught"], "finished": s["finished"],
            "timeout": s.get("timeout"), "styles": {k: v["catch_rate"] for k, v in s["styles"].items()},
            "seconds": round(time.time() - t, 1)}


if __name__ == "__main__":
    model_dir, games, seed = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    jobs = [(model_dir, games, seed, v) for v in sys.argv[4:]]
    with Pool(min(8, len(jobs))) as p:
        for row in p.imap(one, jobs):
            print(json.dumps(row), flush=True)
