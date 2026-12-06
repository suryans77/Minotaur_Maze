# Datasets

The game events themselves live in Elasticsearch (`minotaur-game-*`,
`minotaur-ai-*`). This folder holds what says which of those games form a
dataset: run manifests, and the games that must never be used.

| Path | What |
|---|---|
| `runs/<run-id>.json` | One manifest per dataset-generation run, written by `simbots.datagen` (`simbots/README.md`) |
| `exclusions.json` | Games that never enter a training or evaluation set, with the reason for each. Add entries, never remove one |

## Runs (Phase 3 cold-start set)

Generated on 2026-12-06 against `game-datagen` (`k8s/datagen.yaml`, image
`suryans77/game:p3dev`, `GAME_TIME_SCALE=4`) and the deployed rule-based
`minotaur:7`. Every game was validated against its events in Elasticsearch.

| Run | Styles | Seeds | Attempted | Complete | Valid | Events |
|---|---|---|---|---|---|---|
| `p3-pilot` | all four, 2 each | 9000–9007 | 8 | 8 | 8 | 2,635 |
| `p3-purposeful` | `exit_rusher`, `backtracker`, 160 each | 10000–10319 | 320 | 320 | 320 | 36,937 |
| `p3-aimless` | `right_turner`, `random_walker`, 160 each | 20000–20319 | 320 | 320 | 320 | 114,349 |

A manifest records the plan (styles, games per style, first seed, batch
size, target, time scale), every attempt with its seed, `game_id`, result,
ticks, wall time and late inputs, and, after `verify`, each game's verdict,
problems and indexed event counts, plus a summary with the valid game ids.

## The training set

```sh
python -m simbots.datagen query --runs p3-pilot,p3-purposeful   # prints the Elasticsearch query
```

The query keeps only `source: bot`, the purposeful styles (`exit_rusher`,
`backtracker`), the game ids `verify` marked valid, and removes every id in
`exclusions.json`. Aimless games are in Elasticsearch with their own
`bot_style`, for the dashboards and for comparison, and are never selected
for training: their movement says nothing about where a player is heading.

## Exclusions

Six games, none deleted or modified in Elasticsearch:

| Game | Why |
|---|---|
| `74548681b721489bb80b949586ac83ae`, `935084bde2e548be891aa474732523af`, `9f08e1aca9c449f19dda03ab0f68f634` | Phase 2 drain-probe games, abandoned at once |
| `10b3be7cd307460b9b9c221bb3c0f054` | Phase 2 win-probe, closed after the first state |
| `698f0ecd4f1649d39934e6390fe56352` | Phase 2 field check: tagged `random_walker`, but no bot played it |
| `elk-test-001` | Phase 1 log-pipeline test: a lone `game_start` with build `test` |
