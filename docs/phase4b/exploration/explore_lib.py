"""One exploration combination: rule-based and ML catch rates under some rule changes."""
import time
from pathlib import Path
import trainer.paths  # noqa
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

STYLES = ["exit_rusher", "backtracker"]
KEYS = ("catch_rate", "caught", "escaped", "timeout", "finished")

def run(combo, work: Path, eval_games=100, data_games=300, policy_factory=None, config=None, eval_seed=600000):
    level = load_level(); config = config or load_config()
    combo = dict(combo); tag = combo.pop("tag", None)
    rules = with_rules(load_rule_settings(), combo)
    row = {"combo": {**combo, **({"tag": tag} if tag else {})}}
    t = time.time()
    rb = catch_summary(run_games(level, rules, InProcessDecider(RuleBasedPolicy(level, rules)), STYLES, eval_games, eval_seed))
    ds = simulate_dataset(level, rules, InProcessDecider(RuleBasedPolicy(level, rules)), purposeful=STYLES,
        aimless=["right_turner", "random_walker"], games_per_style=data_games, aimless_games_per_style=50,
        seed=900000, split_salt="minotaur-exit-v1", test_fraction=0.25)
    work.mkdir(parents=True, exist_ok=True)
    save_dataset(ds, work / "dataset.json.gz")
    train(ds, config, level, rules, work / "model", build="explore", commit="explore", log=lambda m: None)
    pred = LightGBMExitPredictor.load(work / "model", level, rules)
    policy = (policy_factory or InterceptPolicy)(level, rules, pred)
    ml = catch_summary(run_games(level, rules, InProcessDecider(policy), STYLES, eval_games, eval_seed))
    row["rule_based"] = {k: rb[k] for k in KEYS}
    row["ml"] = {k: ml[k] for k in KEYS}
    row["rb_styles"] = {s: v["catch_rate"] for s, v in rb["styles"].items()}
    row["ml_styles"] = {s: v["catch_rate"] for s, v in ml["styles"].items()}
    row["seconds"] = round(time.time() - t, 1)
    return row
