"""Phase 4c layout search: maze seed x exit cells x level settings, scored by
how evenly the furthest-exit rule spreads the start cells over the three exits.

Run from mazecore/:  uv run python <this> OUT.jsonl SEED_FROM SEED_TO
"""
import dataclasses
import itertools
import json
import sys
import time
from collections import Counter

import tools.generate_maze as gm
from mazecore.maze import derive_level, load_settings, parse_maze, validate_level
from mazecore.spawn import validate_minotaur_starts

EXIT_SETS = {
    "current": ((11, 1), (1, 19), (23, 19)),
    "corners_n2_s": ((1, 1), (23, 1), (11, 23)),
    "corners_n2_s13": ((1, 1), (23, 1), (13, 23)),
    "corners_s2_n": ((1, 23), (23, 23), (11, 1)),
    "corners_s2_n13": ((1, 23), (23, 23), (13, 1)),
    "w2_e": ((1, 1), (1, 23), (23, 11)),
    "e2_w": ((23, 1), (23, 23), (1, 13)),
    "tri_n_sw_se": ((11, 1), (1, 23), (23, 23)),
    "tri_s_nw_ne": ((13, 23), (1, 1), (23, 1)),
    "pinwheel": ((1, 5), (19, 1), (13, 23)),
    "pinwheel2": ((5, 23), (23, 19), (1, 1)),
    "sides_n_w_e_mid": ((11, 1), (1, 15), (23, 15)),
    "sides_s_w_e_mid": ((13, 23), (1, 9), (23, 9)),
}
SETTINGS = [
    dict(min_start_distance=d, min_route_turns=t, min_route_decisions=5, start_cell_count=n)
    for d, t, n in itertools.product((14, 17, 20), (8, 10), (10, 12))
]


def furthest(maze, cell):
    d = maze.exit_distances
    return -max((d[e.id][cell], -e.id) for e in maze.exits)[1]


def main():
    out, lo, hi = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    base = load_settings(gm.DEFAULT_CONFIG_PATH)
    with open(out, "a") as fh:
        for seed in range(lo, hi):
            t = time.time()
            for name, exits in EXIT_SETS.items():
                gm.EXIT_CELLS = exits
                data = gm.build_level(seed)
                maze = parse_maze(data)
                for s in SETTINGS:
                    settings = dataclasses.replace(base, **s)
                    level = derive_level(maze, settings)
                    v = validate_level(level)
                    row = {"seed": seed, "exits": name, **s, "valid": not v,
                           "codes": sorted({x.code for x in v}),
                           "eligible": len(level.eligible_start_cells)}
                    if level.start_cells:
                        counts = Counter(furthest(maze, c) for c in level.start_cells)
                        row["furthest"] = [counts.get(i, 0) for i in range(3)]
                        ecounts = Counter(furthest(maze, c) for c in level.eligible_start_cells)
                        row["furthest_eligible"] = [ecounts.get(i, 0) for i in range(3)]
                        row["mino_ok"] = not validate_minotaur_starts(level, 15, 6)
                    fh.write(json.dumps(row) + "\n")
            fh.flush()
            print(seed, round(time.time() - t, 1), flush=True)


if __name__ == "__main__":
    main()
