"""Run many exploration combinations in a process pool.
usage: grid.py <grid-name> <out.jsonl> [eval_per_style] [data_per_style]"""
import itertools, json, sys, time
from multiprocessing import Pool
from pathlib import Path
import trainer.paths  # noqa

S = Path("../docs/phase4b/exploration")
SPEEDS = [(0.5, 0.51), (0.6, 0.61), (0.6, 0.65), (0.6, 0.7), (0.8, 0.81), (0.99, 1.0)]

def grid1():
    for ex, sr, tw, (m, p) in itertools.product(["random", "furthest"], [None, 4, 6], [False, True], SPEEDS):
        yield {"active_exit": ex, "start_radius": sr, "through_walls": tw, "speed": m, "player_speed": p}

def grid2():
    for ex, sr, tw, (m, p) in itertools.product(["furthest", "random"], [5, 6, 7, 8], [False, True], [(0.6, 0.61), (0.8, 0.81), (0.99, 1.0)]):
        yield {"active_exit": ex, "start_radius": sr, "through_walls": tw, "speed": m, "player_speed": p}

GRIDS = {"grid1": grid1, "guard1": grid1, "plan2": grid2}

def one(args):
    i, combo, out, ev, dg, name = args
    import explore_lib
    try:
        row = explore_lib.run(combo, Path(f"artifacts/p4b/{name}/c{i}"), ev, dg)
    except Exception as exc:  # report, keep going
        row = {"combo": combo, "error": repr(exc)}
    with open(out, "a") as fh:
        fh.write(json.dumps(row) + "\n")
    return i

def _guard_one(args):
    i, combo, out, ev, dg, name = args
    import explore_lib, guard_lib, plan_lib
    factory = plan_lib.PlanPolicy if name.startswith('plan') else guard_lib.GuardPolicy
    try:
        row = explore_lib.run(combo, Path(f"artifacts/p4b/{name}/c{i}"), ev, dg, policy_factory=factory)
    except Exception as exc:
        import traceback; row = {"combo": combo, "error": traceback.format_exc()[-800:]}
    with open(out, "a") as fh:
        fh.write(json.dumps(row) + "\n")
    return i

if __name__ == "__main__":
    sys.path.insert(0, str(S))
    name, out = sys.argv[1], sys.argv[2]
    ev = int(sys.argv[3]) if len(sys.argv) > 3 else 100
    dg = int(sys.argv[4]) if len(sys.argv) > 4 else 300
    combos = list(GRIDS[name]()) if name in GRIDS else [json.loads(l) for l in open(name)]
    Path(out).write_text("")
    t = time.time()
    with Pool(6) as pool:
        fn = _guard_one if name.startswith(('guard', 'plan')) else one
        for i in pool.imap_unordered(fn, [(i, c, out, ev, dg, Path(name).stem) for i, c in enumerate(combos)]):
            pass
    print(f"{len(combos)} combos in {time.time()-t:.0f}s")

