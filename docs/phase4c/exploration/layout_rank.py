"""Rank the layout search results: valid levels whose start cells are spread
most evenly over the three furthest exits."""
import glob
import json
import sys
from collections import Counter, defaultdict

rows = [json.loads(l) for f in sorted(glob.glob(sys.argv[1])) for l in open(f)]
valid = [r for r in rows if r["valid"] and r.get("mino_ok")]
print(len(rows), "rows,", len(valid), "valid with a centre Minotaur start")


def score(r):
    f = r["furthest"]
    n = sum(f)
    return (min(f) / n, -(max(f) - min(f)), r["eligible"], r["min_route_turns"], r["min_start_distance"])


by_exits = defaultdict(list)
for r in valid:
    by_exits[r["exits"]].append(r)
for name, rs in by_exits.items():
    hist = Counter(min(r["furthest"]) for r in rs)
    print(f"{name:18s} valid={len(rs):5d} min-per-exit histogram {sorted(hist.items())}")

print()
best = sorted(valid, key=score, reverse=True)[: int(sys.argv[2]) if len(sys.argv) > 2 else 30]
for r in best:
    print(r["seed"], r["exits"], r["min_start_distance"], r["min_route_turns"], r["start_cell_count"],
          "furthest", r["furthest"], "eligible", r["eligible"], r["furthest_eligible"])
