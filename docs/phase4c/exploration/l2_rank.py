import glob, json, sys
from collections import Counter, defaultdict
rows = [json.loads(l) for f in sorted(glob.glob(sys.argv[1])) for l in open(f)]
fatal = [r for r in rows if "fatal" in r]
ok = [r for r in rows if "fatal" not in r]
print(len(rows), "rows;", len(fatal), "fatal (", Counter(c for r in fatal for c in r["fatal"]).most_common(), ")")
need = int(sys.argv[2])
# For each settings variant: how many (seed, exits) give >= need eligible per exit
tab = Counter((r["dist"], r["turns"], r["dec"], r["mode"]) for r in ok if min(r["per_exit"]) >= need)
for k, v in sorted(tab.items(), key=lambda kv: (-kv[0][1], -kv[0][2], -kv[0][0], kv[0][3])):
    print(k, v)
print()
strict = lambda r: (r["mode"] == "all", r["turns"], r["dec"], r["dist"], min(r["per_exit"]))
best = sorted((r for r in ok if min(r["per_exit"]) >= need), key=strict, reverse=True)[:40]
for r in best: print(r)
