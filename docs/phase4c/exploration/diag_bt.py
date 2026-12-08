"""Where are backtrackers caught / how do they escape, under the guard policy."""
import random
import sys
from collections import Counter

import trainer.paths  # noqa
from app.rules import Rules
from features.predictor import LightGBMExitPredictor
from mazecore.intercept import InterceptPolicy
from mazecore.maze import load_level
from mazecore.settings import load_rule_settings
from trainer.harness import InProcessDecider, plan, play_game

level, rules = load_level(), load_rule_settings()
pred = LightGBMExitPredictor.load(sys.argv[1], level, rules)
dec = InProcessDecider(InterceptPolicy(level, rules, pred))
chooser = Rules(level, rules)
by = Counter()
cells = Counter()
for style, seed in plan(["backtracker", "exit_rusher"], 250, 500000):
    exit_id, start = chooser.choose_exit_and_start(random.Random(seed))
    events = []
    gm = play_game(level, rules, dec, style, seed, events_out=events)
    steps = [e for e in events if e.get("event") == "step"]
    seen = sum(1 for s in steps if s.get("minotaur_seen"))
    by[(style, exit_id, gm.result, "seen" if seen else "unseen")] += 1
    if gm.result == "caught":
        cells[(style, exit_id, tuple(gm.catch_cell))] += 1
for k in sorted(by):
    print(k, by[k])
print()
for k, v in cells.most_common(25):
    print(k, v)
