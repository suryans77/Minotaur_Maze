import sys, dataclasses, random
sys.path.insert(0, "../docs/phase4b/exploration")
import trainer.paths  # noqa
from mazecore.maze import load_level
from mazecore.settings import load_rule_settings
from mazecore import graph as g
from mazecore.spawn import eligible_minotaur_starts
from app.rules import Rules, MoveSchedule
from trainer.harness import play_game, InProcessDecider, run_games
from mazecore.policy import RuleBasedPolicy
level = load_level(); region = level.minotaur_graph()

def arrival_ticks(speed_h, n):
    """tick of the k-th Minotaur move, k = 1..n"""
    sch = MoveSchedule(speed_h); out = []; t = 0
    while len(out) < n:
        t += 1
        if sch.next_tick(): out.append(t)
    return out

def bound(ex, sr, m, p):
    rules = dataclasses.replace(load_rule_settings(), active_exit=ex, start_radius=sr, speed=m, player_speed=p)
    R = Rules(level, rules)
    # rusher path per start: play a game vs a minotaur policy that never moves near (use far away start): just record steps
    tot = 0; n = 0
    for s in level.start_cells:
        exits = [R.furthest_exit(s)] if ex == "furthest" else [0, 1, 2]
        starts = eligible_minotaur_starts(level, s, 15, region, sr)
        for e in exits:
            # exit_rusher path from the bot directly
            from simbots.bots import ExitRusher
            import random as rnd
            maze = level.maze
            welcome = {"maze": {"grid": list(maze.grid)}, "exits": [{"id": x.id, "cell": list(x.cell)} for x in maze.exits], "active_exit": e, "player": list(s)}
            bot = ExitRusher(welcome, rnd.Random(0))
            from mazecore.movement import player_path, Direction
            psch = MoveSchedule(rules.player_speed_hundredths)
            here = s; t = 0; arrive = {s: 0}; keys = (None, False)
            while here != maze.exits[e].cell if False else here != dict((x.id, x.cell) for x in maze.exits)[e]:
                t += 1
                d = None if keys[0] is None else Direction.parse(keys[0])
                if psch.next_tick() and d is not None:
                    for c in player_path(maze, here, d, rules.run_speed if keys[1] else 1):
                        arrive.setdefault(c, t); here = c
                keys = bot.act({"player": list(here), "minotaur": None})
                if t > 600: break
            ok = 0
            mt = arrival_ticks(rules.speed_hundredths, 200)
            for st in starts:
                reach = g.bfs_distances(region, st)
                if any(c in reach and c in region and (reach[c] == 0 or mt[reach[c]-1] <= at) for c, at in arrive.items() if c != s):
                    ok += 1
            tot += ok / len(starts); n += 1
    return tot / n
for ex in ("furthest", "random"):
    for sr in (None, 4, 6, 8):
        print(ex, sr, " ".join(f"{m}/{p}:{bound(ex, sr, m, p):.2f}" for m, p in ((0.6, 0.61), (0.8, 0.81), (0.99, 1.0))))
