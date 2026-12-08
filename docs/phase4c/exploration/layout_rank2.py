import glob, json, sys
from collections import Counter
rows = [json.loads(l) for f in sorted(glob.glob(sys.argv[1])) for l in open(f)]
codes = Counter(c for r in rows for c in r["codes"])
print("failure codes", codes.most_common())
ok = [r for r in rows if r.get("mino_ok") and set(r["codes"]) <= {"start-count"} | set() and "furthest_eligible" in r]
# eligible-based balance, any start count (stratified selection could pick 4 per exit)
def key(r):
    f = r["furthest_eligible"]; return (min(f), r["min_route_turns"], r["min_start_distance"], sum(f))
seen = set()
for r in sorted(ok, key=key, reverse=True):
    k = (r["seed"], r["exits"], r["min_route_turns"])
    if k in seen: continue
    seen.add(k)
    print(r["seed"], r["exits"], "dist", r["min_start_distance"], "turns", r["min_route_turns"], "codes", r["codes"], "eligible", r["eligible"], r["furthest_eligible"])
    if len(seen) >= int(sys.argv[2]): break
