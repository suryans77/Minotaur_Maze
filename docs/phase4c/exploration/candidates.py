"""Evaluate layout candidates with a start-cell selection balanced across
furthest exits. Run from model/ (needs trainer, game, simbots).

usage: candidates.py IN_RANK.json OUT.jsonl GAMES_PER_STYLE
IN_RANK.json: [[seed, exits_name], ...]
"""
import dataclasses
import json
import statistics
import sys

import trainer.paths  # noqa: F401
import tools_path  # noqa: F401  (mazecore/tools on sys.path)
import tools.generate_maze as gm
from layout_search2 import EXIT_SETS
from mazecore import graph as g
from mazecore.maze import Level, derive_eligible_start_cells, derive_safe_zones, load_settings, parse_maze, route_complexity, validate_level
from mazecore.policy import RuleBasedPolicy
from mazecore.settings import load_rule_settings
from mazecore.spawn import validate_minotaur_starts
from trainer.harness import InProcessDecider, catch_summary, run_games


def furthest_exit(maze, cell):
    return -max((maze.exit_distances[e.id][cell], -e.id) for e in maze.exits)[1]


def select_balanced(maze, eligible, count):
    order = sorted(eligible, key=lambda c: (c[1], c[0]))
    if len(order) <= count:
        return tuple(order)
    complexity = {c: route_complexity(maze, c) for c in order}
    exit_of = {c: furthest_exit(maze, c) for c in order}
    chosen = [max(order, key=lambda c: complexity[c])]
    gap = dict(g.bfs_distances(maze.graph, chosen[0]))
    while len(chosen) < count:
        left = [c for c in order if c not in chosen]
        per = {e.id: sum(1 for c in chosen if exit_of[c] == e.id) for e in maze.exits}
        avail = {exit_of[c] for c in left}
        low = min(per[e] for e in avail)
        pool = [c for c in left if per[exit_of[c]] == low]
        nxt = max(pool, key=lambda c: (gap[c], complexity[c]))
        chosen.append(nxt)
        d = g.bfs_distances(maze.graph, nxt)
        for c in order:
            gap[c] = min(gap[c], d[c])
    return tuple(sorted(chosen, key=lambda c: (c[1], c[0])))


def build(seed, exits_name, count=12):
    gm.EXIT_CELLS = EXIT_SETS[exits_name]
    data = gm.build_level(seed)
    maze = parse_maze(data)
    settings = dataclasses.replace(load_settings(), start_cell_count=count)
    zones = derive_safe_zones(maze, settings)
    eligible = derive_eligible_start_cells(maze, settings, zones)
    starts = select_balanced(maze, eligible, count)
    return data, Level(maze=maze, settings=settings, safe_zones=zones, start_cells=starts, eligible_start_cells=eligible)


def describe(level):
    maze = level.maze
    rows = []
    for s in level.start_cells:
        d = sorted((maze.exit_distances[e.id][s] for e in maze.exits), reverse=True)
        rows.append((furthest_exit(maze, s), d[0] - d[1], d[0]))
    return {
        "per_exit": [sum(1 for r in rows if r[0] == e.id) for e in maze.exits],
        "margin_mean": round(statistics.mean(r[1] for r in rows), 1),
        "margin_min": min(r[1] for r in rows),
        "route_len_mean": round(statistics.mean(r[2] for r in rows), 1),
    }


def main():
    cands = json.load(open(sys.argv[1]))
    out = open(sys.argv[2], "a")
    games = int(sys.argv[3])
    rules = load_rule_settings()
    for seed, name in cands:
        data, level = build(seed, name)
        codes = sorted({v.code for v in validate_level(level)} - {"start-cells"})
        row = {"seed": seed, "exits": name, "exit_cells": [e["cell"] for e in data["exits"]],
               "codes": codes, "eligible": len(level.eligible_start_cells),
               "starts": [list(c) for c in level.start_cells], **describe(level),
               "mino_ok": not validate_minotaur_starts(level, rules.min_start_distance, rules.start_radius)}
        if row["mino_ok"] and games:
            s = catch_summary(run_games(level, rules, InProcessDecider(RuleBasedPolicy(level, rules)),
                                        ["exit_rusher", "backtracker"], games, 600000))
            row["rule_based"] = s["catch_rate"]
            row["rb_styles"] = {k: v["catch_rate"] for k, v in s["styles"].items()}
        out.write(json.dumps(row) + "\n")
        out.flush()
        print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
