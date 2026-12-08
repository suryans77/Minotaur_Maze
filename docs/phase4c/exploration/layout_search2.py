"""Phase 4c layout search, second pass.

Per maze seed and exit placement, the eligible start cells under several level
settings, with the route-complexity rules applied to every exit ("all") or
only to the start's furthest exit ("furthest", the one exit the player is ever
sent to under game.active_exit: furthest). Scored by how many eligible cells
each exit is the furthest exit of, since a selection balanced across exits can
then pick the same number for each.

Run from mazecore/:  uv run python <this> OUT.jsonl SEED_FROM SEED_TO
"""
import itertools
import json
import random
import sys
import time

import tools.generate_maze as gm
from mazecore import graph as g
from mazecore.maze import derive_level, load_settings, parse_maze, route_reach, validate_level

# Exit placements: room cells on the outer ring. Hand-picked pinwheels (each
# exit on a different side, off-centre in the same rotational sense) plus a
# fixed sample of random triples spread around the ring.
HAND = {
    "current": ((11, 1), (1, 19), (23, 19)),
    "pinwheel2": ((5, 23), (23, 19), (1, 1)),
    "pinwheel": ((1, 5), (19, 1), (13, 23)),
    "pw_a": ((1, 1), (23, 9), (9, 23)),
    "pw_b": ((23, 1), (15, 23), (1, 9)),
    "pw_c": ((5, 1), (23, 17), (1, 23)),
    "pw_d": ((1, 3), (21, 1), (17, 23)),
    "pw_e": ((3, 23), (23, 15), (7, 1)),
    "tri_corner_mid": ((1, 1), (23, 13), (11, 23)),
}
RING = sorted({(x, y) for x in range(1, 24, 2) for y in range(1, 24, 2) if x in (1, 23) or y in (1, 23)})


def ring_pos(c):
    x, y = c
    if y == 1:
        return x - 1
    if x == 23:
        return 22 + y - 1
    if y == 23:
        return 44 + 23 - x
    return 66 + 23 - y


rng = random.Random(4)
RANDOM = {}
while len(RANDOM) < 12:
    trio = tuple(sorted(rng.sample(RING, 3)))
    pos = sorted(ring_pos(c) for c in trio)
    gaps = [pos[1] - pos[0], pos[2] - pos[1], 88 - pos[2] + pos[0]]
    if min(gaps) >= 22:
        RANDOM[f"r{len(RANDOM)}"] = trio
EXIT_SETS = {**HAND, **RANDOM}
VARIANTS = list(itertools.product((12, 16, 20), (6, 8, 10), (3, 5), ("all", "furthest")))


def main():
    out, lo, hi = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    base = load_settings(gm.DEFAULT_CONFIG_PATH)
    with open(out, "a") as fh:
        for seed in range(lo, hi):
            t = time.time()
            for name, exits in EXIT_SETS.items():
                gm.EXIT_CELLS = exits
                maze = parse_maze(gm.build_level(seed))
                level = derive_level(maze, base)
                fatal = sorted({v.code for v in validate_level(level)} - {"start-empty", "start-count", "start-cells"})
                if fatal:
                    fh.write(json.dumps({"seed": seed, "exits": name, "fatal": fatal}) + "\n")
                    continue
                ids = [e.id for e in maze.exits]
                dist = maze.exit_distances
                excluded = set(maze.exit_cells).union(*level.safe_zones.values())
                two = [route_reach(maze, i)[1] for i in ids]
                cells = [c for c in maze.walkable - excluded if all(c in t2 for t2 in two)]
                furthest = {c: -max((dist[i][c], -i) for i in ids)[1] for c in cells}
                for d, turns, dec, mode in VARIANTS:
                    def ok(c, i):
                        return maze.route_turns[i].get(c, -1) >= turns and maze.route_decisions[i].get(c, -1) >= dec
                    elig = [
                        c for c in cells
                        if all(dist[i][c] >= d for i in ids)
                        and (all(ok(c, i) for i in ids) if mode == "all" else ok(c, furthest[c]))
                    ]
                    counts = [sum(1 for c in elig if furthest[c] == i) for i in ids]
                    fh.write(json.dumps({"seed": seed, "exits": name, "dist": d, "turns": turns, "dec": dec,
                                         "mode": mode, "eligible": len(elig), "per_exit": counts}) + "\n")
            fh.flush()
            print(seed, round(time.time() - t, 1), flush=True)


if __name__ == "__main__":
    main()
