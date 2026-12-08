# Phase 4c exploration: raw results and the scripts that made them

One-off experiment scripts behind the numbers in
[`../../PHASE4_GATE.md`](../../PHASE4_GATE.md#phase-4c-new-layout-and-path-prediction).
They are evidence, not part of the pipeline: the pipeline commands are
`python -m trainer simulate | train | gates | ablation | sweep | fun-check`.

Run them from the repo root with `run.sh`, which uses a package's environment
(`mazecore` for the layout search, `model` for everything that plays games):

```sh
docs/phase4c/exploration/run.sh mazecore layout_search2.py /tmp/l2.jsonl 816 1066
docs/phase4c/exploration/run.sh model rounds.py model/artifacts/p4c/base 1 6
docs/phase4c/exploration/run.sh model exp_variants.py model/artifacts/p4c/base/round2/model 500 500000 path guard4b rule_based
```

Every game is played in process by the real game session, rules, bots and
Minotaur policies (`model/trainer/harness.py`). Evaluation seeds: 500000
(1,000-game comparisons), 400000 (fun gate), 600000 (settings sweep),
1100000 (fresh seeds, never used for a choice). Training data: 900000 upward.
So no evaluation game is ever a training game.

## Layout

| Result file | Script | What |
|---|---|---|
| `layout-search-first-pass.json` | `layout_search.py`, `layout_rank.py`, `layout_rank2.py` | 1,000 maze seeds × 13 exit placements × 12 level settings with the Phase 2 start selection. Valid levels almost never give every exit a start cell |
| `layout-search-summary.json` | `layout_search2.py` (`search_all.sh`), `l2_rank.py` | 2,000 seeds × 21 exit placements: eligible start cells per furthest exit under the committed rules and 35 variants. The raw output (163 MB) is not kept; rerun `search_all.sh` to rebuild it |
| `cands_eval.jsonl` | `candidates.py` (`cands.json`) | The 13 layouts with at least 4 eligible start cells per exit under the committed rules, with the start cells balanced 4/4/4, and 200 games against the rule-based Minotaur |
| (printed) | `cands2.py` (`cands.json`, `top3.json`) | The same with tied cells excluded, spread metrics and maps. Chosen: seed 2238, exits `[1, 3]`, `[21, 1]`, `[17, 23]` |

## Path prediction and policies

| Result file | Script | What |
|---|---|---|
| `route-accuracy.json` | `exp_route.py`, `route_lib.py` | Which way into the safe zone (approach cell) the player takes: prior, shortest route, LightGBM approach model |
| `variants-1000.jsonl` | `exp_variants.py`, `policy_variants.py`, `plan_variants.py`, `oracle.py` | Policy variants, 1,000 games each (seed 500000): Phase 4b guarding, a learned approach model, predicted detours around the Minotaur, path prediction from the possible start cells, meeting the player on the predicted path, start-share weighting, and an oracle told the true exit |
| (printed) | `diag_bt.py` | Catches and escapes by style, exit and whether the Minotaur ever saw the player |
| `bound-exit-rusher.txt` | `rusher_bound.py` | Share of games in which a Minotaur told the start and exit could reach the exit rusher's real path in time |

## Training and settings

| Result file | Script | What |
|---|---|---|
| `rounds.jsonl` | `rounds.py` | Rounds 1 to 6: each trained on 1,400 games against the previous round's Minotaur, scored on 1,000 games, the 60-game fun gate and exit accuracy |
| `alt-models-1000.jsonl` | `alt_models.py`, `aggregate.py` | Other models on the round-2 data: LightGBM settings, multinomial logistic regression, and rounds 1–3 pooled |
| `sweep1.jsonl` | `settings_sweep.py` | One rule change at a time (speeds, start radius, hearing radius, hearing through walls, memory, sight range): a round-1 model for each, 1,000 games against both Minotaurs |
