"""Speed level sweep with the guard policy, plus an oracle-exit diagnostic (cheats: never a candidate)."""
import json, sys, time, random
from multiprocessing import Pool
from pathlib import Path
S = "../docs/phase4b/exploration"
sys.path.insert(0, S)
import trainer.paths  # noqa

BASE = {"active_exit": "furthest", "start_radius": 6, "through_walls": False}
CANDS = [dict(BASE, tag=f"s{m}", speed=m, player_speed=p) for m, p in ((0.7, 0.71), (0.8, 0.81), (0.9, 0.91), (0.99, 1.0), (0.8, 0.85), (0.8, 0.9))]

class Oracle:
    model_version = "model-oracle"
    exit = None
    def predict(self, track, tick, minotaur):
        from mazecore.intercept import ExitPrediction
        return ExitPrediction(self.exit, 1.0)

def one(c):
    from mazecore.maze import load_level
    from mazecore.settings import load_rule_settings
    from mazecore.policy import RuleBasedPolicy
    from features.predictor import LightGBMExitPredictor
    from trainer.config import load_config
    from trainer.harness import InProcessDecider, run_games, catch_summary, plan, play_game
    from trainer.simulate import simulate_dataset, with_rules
    from trainer.train import train
    from app.rules import Rules
    import guard_lib
    c = dict(c); tag = c.pop("tag")
    level = load_level(); rules = with_rules(load_rule_settings(), c)
    styles = ["exit_rusher", "backtracker"]
    work = Path(f"artifacts/p4b/big2/{tag}"); work.mkdir(parents=True, exist_ok=True)
    ds = simulate_dataset(level, rules, InProcessDecider(RuleBasedPolicy(level, rules)), purposeful=styles,
        aimless=["right_turner", "random_walker"], games_per_style=600, aimless_games_per_style=100,
        seed=900000, split_salt="minotaur-exit-v1", test_fraction=0.25)
    train(ds, load_config(), level, rules, work / "model", build="explore", commit="explore", log=lambda m: None)
    pred = LightGBMExitPredictor.load(work / "model", level, rules)
    row = {"tag": tag, "combo": c}
    s = catch_summary(run_games(level, rules, InProcessDecider(guard_lib.GuardPolicy(level, rules, pred)), styles, 500, 600000))
    row["ml_guard"] = {"rate": s["catch_rate"], "styles": {k: v["catch_rate"] for k, v in s["styles"].items()}}
    s = catch_summary(run_games(level, rules, InProcessDecider(RuleBasedPolicy(level, rules)), styles, 500, 600000))
    row["rule_based"] = {"rate": s["catch_rate"], "styles": {k: v["catch_rate"] for k, v in s["styles"].items()}}
    oracle = Oracle(); dec = InProcessDecider(guard_lib.GuardPolicy(level, rules, oracle)); games = []
    chooser = Rules(level, rules)
    for style, seed in plan(styles, 500, 600000):
        oracle.exit = chooser.choose_exit_and_start(random.Random(seed))[0]
        games.append(play_game(level, rules, dec, style, seed))
    s = catch_summary(games)
    row["oracle_guard"] = {"rate": s["catch_rate"], "styles": {k: v["catch_rate"] for k, v in s["styles"].items()}}
    with open(f"{S}/big2.jsonl", "a") as fh:
        fh.write(json.dumps(row) + "\n")

if __name__ == "__main__":
    open(f"{S}/big2.jsonl", "w").close()
    with Pool(6) as p:
        list(p.imap_unordered(one, CANDS))
    for l in open(f"{S}/big2.jsonl"):
        r = json.loads(l)
        print(r["tag"], r["combo"]["speed"], r["combo"]["player_speed"], {k: (r[k]["rate"], r[k]["styles"]) for k in ("rule_based", "ml_guard", "oracle_guard")})
