import sys
import trainer.paths  # noqa
from mazecore.maze import load_level
from mazecore.settings import load_rule_settings
from mazecore import graph as g
from trainer.simulate import with_rules
from app.rules import Rules
from mazecore.spawn import eligible_minotaur_starts
level = load_level(); m = level.maze
region = level.minotaur_graph()
def bound(ex, sr, ms_speed, p_speed):
    import dataclasses; rules = dataclasses.replace(load_rule_settings(), **{"active_exit": ex, "start_radius": sr, "speed": ms_speed, "player_speed": p_speed})
    R = Rules(level, rules); tot = 0; n = 0
    for s in level.start_cells:
        exits = [R.furthest_exit(s)] if ex == "furthest" else [0, 1, 2]
        starts = eligible_minotaur_starts(level, s, 15, region, sr)
        for e in exits:
            dist = m.exit_distances[e]; route=[s]; h=s
            while dist[h]>0:
                h=next(n2 for n2 in m.graph[h] if dist.get(n2)==dist[h]-1); route.append(h)
            ok = 0
            for st in starts:
                reach = g.bfs_distances(region, st)
                if any(c in reach and reach[c]/ms_speed <= i/p_speed for i, c in enumerate(route)): ok += 1
            tot += ok/len(starts); n += 1
    return tot/n
for ex in ("furthest", "random"):
    for sr in (None, 3, 4, 5, 6, 8):
        print(ex, sr, " ".join(f"{m_}/{p}:{bound(ex, sr, m_, p):.2f}" for m_, p in ((0.6, 0.61), (0.8, 0.81), (0.6, 0.7), (0.8, 0.6), (1.0, 0.6))))
