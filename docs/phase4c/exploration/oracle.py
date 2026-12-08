"""Diagnostic (cheats, never a candidate): the committed ML policy with an exit
predictor that is told the true exit, vs the trained model, same games.

usage: oracle.py MODEL_DIR GAMES_PER_STYLE SEED
"""
import json
import random
import sys

import trainer.paths  # noqa: F401
from app.rules import Rules
from features.predictor import LightGBMExitPredictor
from mazecore.intercept import ExitPrediction, InterceptPolicy
from mazecore.maze import load_level
from mazecore.settings import load_rule_settings
from trainer.harness import InProcessDecider, catch_summary, plan, play_game


class Oracle:
    model_version = "model-oracle"
    exit = None

    def predict(self, track, tick, minotaur):
        probs = tuple(1.0 if i == self.exit else 0.0 for i in range(3))
        return ExitPrediction(self.exit, 1.0, probs)


level, rules = load_level(), load_rule_settings()
games, seed = int(sys.argv[2]), int(sys.argv[3])
oracle = Oracle()
dec = InProcessDecider(InterceptPolicy(level, rules, oracle))
chooser = Rules(level, rules)
played = []
for style, s in plan(["exit_rusher", "backtracker"], games, seed):
    oracle.exit = chooser.choose_exit_and_start(random.Random(s))[0]
    played.append(play_game(level, rules, dec, style, s))
o = catch_summary(played)
print(json.dumps({"oracle": o["catch_rate"], "styles": {k: v["catch_rate"] for k, v in o["styles"].items()}}))
