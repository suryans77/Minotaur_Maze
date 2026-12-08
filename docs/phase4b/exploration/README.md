# Phase 4b exploration: raw results and the scripts that made them

One-off experiment scripts behind the numbers in
[`../../PHASE4_GATE.md`](../../PHASE4_GATE.md#phase-4b-rule-changes-and-retraining).
They are evidence, not part of the pipeline: the pipeline commands are
`python -m trainer simulate | train | gates | ablation | sweep | fun-check`.

Run them from `model/` so `trainer`, `mazecore`, `features`, `game/` and
`simbots/` import:

```sh
cd model
PYTHONPATH=.:../docs/phase4b/exploration uv run python ../docs/phase4b/exploration/grid.py grid1 /tmp/out.jsonl 100 300
```

Every game is played in process by the real game session, rules, bots and
Minotaur policies (`model/trainer/harness.py`). Evaluation seeds start at
600000 (grids, 1,000-game candidates) and training data seeds at 900000, so no
evaluation game is ever a training game.

| Result file | Script | What |
|---|---|---|
| `grid-intercept.jsonl` | `grid.py grid1` + `explore_lib.py` | 72 combinations: exit rule × Minotaur start radius (anywhere, 4, 6) × hearing through walls × 6 speed pairs. Per combination: 200 games against the rule-based Minotaur, a LightGBM model trained on 600 simulated games, 200 games against the Phase 4 ML Minotaur (interception, no guarding) |
| `grid-guard.jsonl` | `grid.py guard1` + `guard_lib.py` | The same 72 combinations, the ML Minotaur guarding the predicted exit while patrolling (the prototype of what is now in `mazecore/mazecore/intercept.py`) |
| `grid-start-planner.jsonl` | `grid.py plan2` + `plan_lib.py` | 48 combinations with a planner that infers the player's possible start cells from the Minotaur's own start. No better than guarding; not adopted |
| `candidates-1000.jsonl` | `big.py` (writes `big.jsonl`) | Six candidate settings and two reference settings outside the "player always faster" rule, 1,000 games each against rule-based, ML interception and ML guarding |
| `speed-levels-and-oracle-1000.jsonl` | `big2.py` (writes `big2.jsonl`) | Speed levels 0.7 to 0.99 at the chosen rules, 1,000 games each, plus an oracle that is told the true exit (a diagnostic that cheats; never a candidate) |
| `bound-walking.txt` | `bound.py` | Share of games in which a Minotaur that knows the player's start and exit can reach some cell of the player's route no later than a player who only walks |
| `bound-exit-rusher.txt` | `rusher_bound.py` | The same against the exit rusher's real path, sprints included (exact for that bot) |
