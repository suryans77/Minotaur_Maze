"""Candidates again, start cells restricted to a unique furthest exit (margin >= MIN_MARGIN), with spread metrics and a map."""
import itertools, json, statistics, sys
import trainer.paths  # noqa
import tools_path  # noqa
import candidates as C
from mazecore import graph as g
from mazecore.maze import Level
from mazecore.policy import RuleBasedPolicy
from mazecore.settings import load_rule_settings
from mazecore.spawn import validate_minotaur_starts
from trainer.harness import InProcessDecider, catch_summary, run_games

MIN_MARGIN = int(sys.argv[3])

def margin(maze, c):
    d = sorted((maze.exit_distances[e.id][c] for e in maze.exits), reverse=True)
    return d[0] - d[1]

def show(level):
    maze = level.maze
    rows = [list(r) for r in maze.grid]
    for s in level.start_cells:
        rows[s[1]][s[0]] = "abc"[C.furthest_exit(maze, s)]
    for e in maze.exits:
        rows[e.cell[1]][e.cell[0]] = "ABC"[e.id]
    return ["".join(r) for r in rows]

rules = load_rule_settings()
games = int(sys.argv[2])
for seed, name in json.load(open(sys.argv[1])):
    data, level0 = C.build(seed, name)
    maze = level0.maze
    elig = tuple(c for c in level0.eligible_start_cells if margin(maze, c) >= MIN_MARGIN)
    starts = C.select_balanced(maze, elig, 12)
    level = Level(maze=maze, settings=level0.settings, safe_zones=level0.safe_zones, start_cells=starts, eligible_start_cells=elig)
    d = {s: g.bfs_distances(maze.graph, s) for s in starts}
    pair = [d[a][b] for a, b in itertools.combinations(starts, 2)]
    row = {"seed": seed, "exits": name, "eligible": len(elig), **C.describe(level),
           "pair_mean": round(statistics.mean(pair), 1), "pair_min": min(pair),
           "xy_sd": round(statistics.pstdev([s[0] for s in starts]) + statistics.pstdev([s[1] for s in starts]), 1),
           "mino_ok": not validate_minotaur_starts(level, rules.min_start_distance, rules.start_radius)}
    if row["per_exit"] != [4, 4, 4]:
        print("UNBALANCED", row); continue
    if games and row["mino_ok"]:
        s = catch_summary(run_games(level, rules, InProcessDecider(RuleBasedPolicy(level, rules)), ["exit_rusher", "backtracker"], games, 600000))
        row["rule_based"] = s["catch_rate"]
    print(json.dumps(row))
    print("\n".join(show(level)))
