# Phase 4 gate review

> **Final status (2026-12-14): PASS.** Every Phase 4 gate passed live
> ([live delivery](#live-delivery-2026-12-11-to-2026-12-14)); `model-p4c-r2` is
> deployed. This file keeps the review as it developed: the "Decisions
> needed" sections below were resolved by Phases 4b and 4c, and the SRS
> items they raised were reconciled on 2026-12-14
> ([SRS_RECONCILIATION.md](SRS_RECONCILIATION.md)).

Status of the Phase 4 ("ML Minotaur and model pipeline") exit gate in
[`BUILD_PLAN.md`](BUILD_PLAN.md). Checked on **2026-12-06** on the demo machine
(WSL2 Ubuntu, Docker Desktop, ELK 8.19.26, basic licence). The working tree is
on top of commit `70979c7` and is **not committed**: nothing in this review has
run in Jenkins yet.

**Summary.** The code is in place: the shared `features/` module, the LightGBM
exit predictor, ML hunting with interception, the model pipeline, the
conditional fun check, the accuracy alert and the model dashboard. The
latency and fallback gates pass on measured evidence. The model beats the
"nearest exit" baseline by a wide margin. **The fun gate fails and cannot be
met with the current settings.** The best catch rate in the full FR-M-20 sweep
is 16 %, against a 40–60 % band. So, as things stand, the model pipeline
blocks every candidate and no model can reach the cluster. That needs a team
decision; see [Decisions needed](#decisions-needed).

**Update, 2026-12-07: Phase 4b.** Four rule changes were tried in every
combination and a new model was trained under the chosen rules. The best
catch rate rose from 9–13 % to **32 %** (1,000 games; 31.9 % on fresh seeds),
against 23–24 % for the rule-based Minotaur. That is still below 40 %. A
geometric bound shows 40 % cannot be reached against these bots while the
player is always faster than the Minotaur. See
[Phase 4b](#phase-4b-rule-changes-and-retraining). The sections between here
and Phase 4b are the Phase 4 record of 2026-12-06, under the old rules.

**Update, 2026-12-08: Phase 4c.** A new 25 × 25 maze and new exit positions
give every exit the same number of start cells: 4 of 12 each, instead of 9 of
10 for one exit. The ML Minotaur now predicts the player's **path**, not only
the exit, and meets the player on it instead of waiting at the end of the
exit's safe zone. Retrained on the new layout, `model-p4c-r2` catches
**56.7 %** (1,000 games; 56.9 % on fresh seeds), against 28.0 % (25.9 %) for
the rule-based Minotaur. It **passes the fun gate at 56.7 % (34/60)** and the
quality gate. Further training rounds and other models plateaued at the same
level. See [Phase 4c](#phase-4c-new-layout-and-path-prediction).

## Exit gate

| # | Gate item | Status | Evidence |
|---|---|---|---|
| G1 | A push under `model/` deploys a new model whose version shows in the game UI and in Kibana | **PENDING** | Needs a Jenkins run of `Jenkinsfile.model`. Blocked by G3: every candidate currently fails the fun gate, so the pipeline would stop before Publish. The Minikube control plane is also stopped (see [Cluster](#cluster)) |
| G2 | At least one model build blocked by a gate, with the measured number visible in Jenkins | **PENDING** (Jenkins); local evidence only | `python -m trainer verdict` on the dev model exits 1: `fun: FAIL — catch rate 11.7% is outside 40.0%-60.0% (too easy: the player escapes)`. The pipeline prints the same lines in its Gates stage. No failure was manufactured; the first real pipeline run will be blocked by this gate |
| G3 | Catch rate against the purposeful bots between 40 % and 60 % | **FAIL** | 11.7 % (7 of 60 games) at the current settings. Full sweep, 200 games per combination: 9.0 %, 12.5 %, 16.0 %. See [Fun gate and sweep](#fun-gate-and-sweep) |
| G4 | Beats "nearest exit" at 50 % of game time, and the 33 % floor throughout | **FAIL** (one checkpoint) | At 50 %: **39.1 %** vs nearest exit 7.6 % → **PASS**. Floor: 9 of 10 checkpoints above it; at 10 % the model gets **32.6 %** (30/92, 95 % CI 23.9–42.7 %) → **FAIL** |
| G5 | The ML Minotaur catches more often than the rule-based one at identical settings | **FAIL** (not shown) | 13.0 % (26/200) vs 10.5 % (21/200) on the same seeds. Higher, but not "clearly higher" (FR-M-19): the difference is 5 games in 200 |
| G6 | Killing the minotaur service mid-game triggers the rule-based fallback with no visible break | **PASS** (Docker Compose, not yet on Minikube) | 16 bot games, minotaur container killed 4 s in: all 16 ended normally, 1,676 `deadline` and 6 `error` fallbacks, 0 `error` events. After a restart the ML Minotaur answers again. Also covered by `model/test/test_fallback.py` |

## Phase 4 work items

| Item | Status | Evidence |
|---|---|---|
| `features/` shared module (FR-M-23): one schema, imported by `model/` and `minotaur/` | **PASS** | `features/features/schema.py` (27 features, schema hash `7835153e68c62c02`). Training and serving import the same extractor. Tests: train/serve identity, no future information (leakage), and end to end from the events of a real ML game to the replayed features |
| LightGBM exit predictor, settings in `model/config.yaml` | **PASS** | 7-day window, purposeful bots only, aimless bots for evaluation only, `datasets/exclusions.json` respected, split by `game_id` (0 overlap), refuses to train on too little data. Full metadata in [`phase4/model-dev-metadata.json`](phase4/model-dev-metadata.json) |
| Nearest-exit baseline and 33 % floor (FR-M-18) | **PASS** (implemented); result is G4 | `features.predictor.NearestExitPredictor`, scored offline as in SRS Appendix B. A `null` prediction counts as wrong |
| Quality gate (FR-M-10) | **PASS** | 39.1 % ≥ production (rule-based, 7.6 %) and > nearest exit (7.6 %) at 50 %. Accuracy only; catch rate is never used for it |
| Fun gate (FR-M-11) | **Implemented; FAILS** | See G3 |
| Latency gate (FR-M-12, NFR-01) | **PASS** | p95 **2.9 ms** under the pod limits. See [Latency](#latency) |
| ML hunting: A* chase, interception, patrol; model version in every response | **PASS** | `mazecore/mazecore/intercept.py`. `/api/info` and every decision carry `model_version` |
| `Jenkinsfile.model` (FR-M-13 to FR-M-15) | **Written; PENDING** Jenkins run | Fetch → train → gates → verdict → build `minotaur:model-<build>` → publish → deploy (`ansible/deploy-model.yml`) → verify → `model_deployed`. Triggers: manual, push under `model/` or `features/`, cron `0 2 * * *`. Credentials `elastic-password`, `dockerhub-creds`. No `latest` tag. Rollback: `kubectl -n minotaur rollout undo deployment/minotaur` |
| Conditional fun check in the app pipeline (FR-D-23) | **Written; PENDING** Jenkins run | `Jenkinsfile`, stage "Fun check", only when `config/game.yaml` changes: 30 bot games against the production model. FR-D-24 unchanged |
| Live accuracy per model version (FR-M-16) | **PASS** (query); rule **PENDING** apply | Live today: `rule-based` 6.4 % over 7,033 outcomes. Alert rule `elk/kibana/alerts/rule-minotaur-model-accuracy.json`, checked on scratch indices. See [Accuracy alert](#accuracy-alert) |
| Minotaur model dashboard | **Built; PENDING** import | `elk/kibana/dashboard-model.ndjson` from `build_saved_objects.py`. Not imported into the running Kibana yet |
| `source` / `bot_style` tagging (FR-M-17) | **PASS** (from Phase 3) | Unchanged |
| Ablation (FR-M-19) | **FAIL** (not shown) | See G5 |
| Settings sweep (FR-M-20) | **PASS** (ran in full); no setting reaches the band | 200 games × 3 combinations, for both Minotaurs. `config/game.yaml` **not changed** |
| First classmate playtest | **PENDING** | Not something this review can do |
| Trainer as a Kubernetes Job (FR-D-15) | **PENDING / deviation** | The trainer runs as a Docker container in the Jenkins agent, like the other pipeline tools. See [Decisions needed](#decisions-needed) |
| Tests, lint, Docker test stages, kustomize, Ansible syntax | **PASS** | See [Verification](#verification) |

## Model

`model-dev`, trained locally from Elasticsearch over the 7-day window
(2026-11-29 to 2026-12-06), with the same command the pipeline runs. It is a
development artifact, not published and not deployed.

| | Games | Rows |
|---|---|---|
| Train (purposeful) | 232 | 12,026 |
| Test (purposeful, held out by `game_id`) | 92 | 4,696 |
| Aimless (evaluation only) | 324 | 56,335 |

In the window: 701 games. Removed: 1 excluded, 52 not in a verified run.

Accuracy on the 92 held-out games (offline replay, SRS Appendix B):

| Game time | 10 % | 20 % | 30 % | 40 % | **50 %** | 60 % | 70 % | 80 % | 90 % | 100 % | Mean |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `model-dev` | 32.6 | 35.9 | 35.9 | 38.0 | **39.1** | 35.9 | 41.3 | 55.4 | 54.4 | 50.0 | 41.9 |
| Nearest exit | 1.1 | 2.2 | 4.3 | 5.4 | **7.6** | 10.9 | 16.3 | 22.8 | 22.8 | 22.8 | |
| Aimless bots, `model-dev` | 35.5 | 36.7 | 35.8 | 31.2 | 32.4 | 32.1 | 33.3 | 37.0 | 36.4 | 34.6 | 34.5 |

The nearest-exit baseline is low because it has no answer until the Minotaur
has seen or heard the player, and SRS FR-M-18 counts that as wrong. On the
rows where the Minotaur has a recent observation, the model and nearest exit
are close (about 59 % vs 62 %). In a 200-game diagnostic run, the Minotaur
never saw or heard the player at all in 143 games.

**Weakness of the quality gate.** A deliberately untrained candidate (one
boosting round at learning rate 1e-6, `--gate-test untrained`) predicts the
same exit every time and scores 23.9 % at 50 %. That is enough to pass the
quality gate against today's production (rule-based, 7.6 %). It is still
stopped by the fun gate and, as a gate-test build, is always refused by the
verdict (exit 1). Once a real model is in production, the "≥ production"
comparison closes this gap.

## Fun gate and sweep

All games use the real game session, rules and bots in process, at the
settings in `config/game.yaml`, against the purposeful styles.

**Fun gate**, `model-dev`, speed 0.6, 60 games: **11.7 %** (exit_rusher 4/30,
backtracker 3/30). 0 fallbacks, 0 errors.

**Sweep (FR-M-20)**, 200 games per combination, seed 600000. Both Minotaurs
play the same seeds:

| Speed | Sight range | ML catch rate | Rule-based catch rate |
|---|---|---|---|
| 0.6 (current) | whole corridor | 9.0 % | 7.5 % |
| 0.8 | whole corridor | 12.5 % | 12.0 % |
| 1.0 (maximum) | whole corridor | **16.0 %** (selected) | 14.5 % |

Only speed is varied. A `null` sight range is already the whole corridor, the
most the Minotaur can see, so sight range cannot raise the catch rate. 1.0 is
the top of the allowed speed range (SRS 3.2 and 4.2). The objective
`abs(catch_rate − 50)` selects speed 1.0, but no combination reaches the band.
Reports: [`phase4/sweep-ml.json`](phase4/sweep-ml.json),
[`phase4/sweep-rule-based.json`](phase4/sweep-rule-based.json).

**Ablation (FR-M-19)**, speed 0.6, seed 500000, 100 games per style:

| Minotaur | Caught | Catch rate | exit_rusher | backtracker |
|---|---|---|---|---|
| Rule-based | 21 / 200 | 10.5 % | 16 % | 5 % |
| ML (`model-dev`) | 26 / 200 | 13.0 % | 17 % | 9 % |

Report: [`phase4/ablation.json`](phase4/ablation.json).

**Why the catch rate is low.** Catches depend on seeing the player first, and
most catches come from the chase rather than from interception. Better exit
prediction cannot help in games where the Minotaur never finds the player.
The Build Plan's mitigation for this risk is to widen the sweep range first,
and only as a last resort widen the band to 35–65 %. Even that band is far
above 16 %.

## Latency

`python -m trainer latency`: paced bot games at 10 ticks/s replay recorded
decision requests against the candidate image. The image runs with the
minotaur pod's limits (`--cpus 0.5 --memory 192m`). The 40-game load in NFR-01
is spread over 5 pods, so 8 games per pod is the gate's load.

| Load | Requests | p50 | p95 | p99 | Max | Failures |
|---|---|---|---|---|---|---|
| 8 games | 3,000 | | **3.3 ms** | | | 0 |
| 20 games | 3,000 | 1.96 ms | **2.88 ms** | 43.6 ms | 78.8 ms | 0 |

Every response carried `model-dev`. Service-side p95 1.24 ms, memory 67 MiB.
The p95 limit is 20 ms. The tail above 50 ms is rare, but each such request
would become a `deadline` fallback in a real game.

## Fallback

Two checks of FR-M-22 with the ML Minotaur:

1. **Docker Compose** (`p4-fallback` project, removed afterwards): game,
   frontend and the minotaur image with `model-dev` baked in. 16 bot games
   started, minotaur container killed after 4 s. Bots exit code 0: every game
   reached its normal end. Game log: 1,676 `fallback` events with `deadline`
   and 6 with `error`, 0 `error` events. Live outcomes after the kill are
   marked `from_fallback: true` with `model_version: rule-based`. After
   `start minotaur`, 4 more games completed and decisions came from
   `model-dev` again.
2. **Tests** (`model/test/test_fallback.py`): the service stopped mid-game,
   intermittent `deadline` and `error` failures, and all decisions failing.
   The last case gives exactly the rule-based game. ML memory survives the
   fallback ticks.

Not yet done on Minikube by deleting the minotaur pod. That is part of the
cluster run under G1.

## Accuracy alert

FR-M-16, ES|QL rule on the basic licence (`.index` and `.server-log`
connectors). Live accuracy per `model_version` (all checkpoints,
`from_fallback: false`, 30-day window, at least 300 outcomes) is compared with
that version's `metrics.accuracy_mean` from `model_trained`. The rule alerts
when live accuracy is more than 10 points lower.

`elk/kibana/check_accuracy_alert.py` runs the rule's query on scratch indices
created with the real mappings, holding five controlled versions. Only the
one 15 points below its gate score (30.0 % vs 45.0 %, 400 outcomes) is
flagged. The scratch indices are deleted afterwards.

**Not applied yet** at the time of writing. The running ELK needs `ansible-playbook ansible/elk.yml` (applied on 2026-12-11 under approval A9).
That run loads the new mappings (`metrics.*` as numbers), the Logstash
allow-list for `model_trained`, the rule and the dashboard. Until it has run
and a `model_trained` event exists, the rule cannot evaluate on the real
indices.

## Cluster

Read-only checks at the end of this review: `minikube status` reports host
Running, kubelet **Stopped**, apiserver **Stopped**, kubeconfig Misconfigured
(it points at port 62430; the container now publishes 54322). The `minikube`
container started at 2026-12-06T10:21:30Z with 0 restarts and no OOM kill.
Nothing in this phase touched the cluster, and it was **not restarted**. So
`game-datagen` replicas could not be read; nothing scaled it.

## Verification

| Check | Result |
|---|---|
| Unit and integration tests | mazecore 332, features 15, minotaur 28, game 152, simbots 48, model 48 passed |
| `python3 -m unittest discover -s elk/test` | 27 passed |
| `ruff check` and `ruff format --check` | Clean |
| `docker build --target test` for mazecore, game, simbots, minotaur, model | All pass, lint included |
| `build_saved_objects.py --check` | Up to date (output is idempotent) |
| `check_accuracy_alert.py` | Pass (re-runnable) |
| `kubectl kustomize` (as the deploy role renders it) | 11 objects |
| `ansible-playbook --syntax-check` (site, elk, deploy, deploy-model) | OK |
| gitleaks over the working tree | 5 findings, all in the git-ignored `.env`; none in tracked or new files |

Left behind: no containers, images or scratch indices from this phase. The
dev model and reports are in the git-ignored `model/artifacts/`.

## Decisions needed

1. **Fun band (G3).** No speed or sight-range setting reaches 40 %. Options:
   change the game itself (for example the noise radius or the time limit),
   which needs a new SRS 4.2 range and a new sweep; or widen the band, which
   the Build Plan allows only to 35–65 % and which would still not be met.
   Until then the model pipeline refuses every candidate. Adopting the
   sweep's pick (speed 1.0) would also remove the headroom the CR-11 demo
   needs to raise the speed (SRS 3.2 keeps it below 1.0).
2. **Ablation (G5).** The ML Minotaur is only slightly better than the
   rule-based one. That follows from the same detection limit as G3.
3. **The 33 % floor at 10 % game time (G4).** 32.6 %, with the floor inside
   the confidence interval. Early predictions are close to random by design
   (SRS Appendix B note).
4. **FR-D-15.** Run the trainer as a Kubernetes Job, or amend the SRS to
   record that it runs as a container in Jenkins. No SRS change has been made.
5. **Restart Minikube** before the Jenkins runs for G1, G2 and G6 on the cluster.

## Open items

1. Run `ansible-playbook ansible/elk.yml` to apply the mappings, Logstash
   change, alert rule and dashboard.
2. Create the `minotaur-model` Jenkins job (Pipeline from SCM, Script Path
   `Jenkinsfile.model`, credentials `elastic-password` and `dockerhub-creds`).
3. Commit and push. A push to `model/` then starts the model pipeline. It is
   expected to be blocked by the fun gate, which gives G2.
4. G1 after the fun band is resolved; G6 on Minikube.

---

## Phase 4b: rule changes and retraining

> Phase 4c replaced the level and the model, and changed the ML Minotaur's
> patrol. The rules adopted here still hold. The numbers below are for the
> Phase 2 level (seed 1048) and `model-p4b-r3`.

Checked on **2026-12-07**, same machine, working tree still **not committed**.
Everything below ran in process (the real game session, rules, bots and
Minotaur policies; `model/trainer/harness.py`). Nothing touched the cluster,
Docker or Elasticsearch. The Phase 3 dataset, `datasets/exclusions.json` and
`game-datagen` were not touched.

### The request

Raise the catch rate with four levers, alone or combined, and train the
Minotaur until it reaches 40 % on these tests, or until the progress is
substantial:

1. the Minotaur always starts around the middle of the maze;
2. the active exit is the one furthest from the player's start;
3. if necessary, the Minotaur hears running through walls;
4. lower the player's speed relative to the Minotaur's as far as needed, but
   the player must always be faster.

A model other than LightGBM was allowed, as long as it is simple.

### Result

| | Phase 4 (old rules) | **Phase 4b** |
|---|---|---|
| Fun gate (60 games, seed 400000) | 11.7 % | **33.3 %** (20/60): exit_rusher 13/30, backtracker 7/30 |
| Ablation, 1,000 games (seed 500000): ML | 13.0 % (200 games) | **32.1 %** (321/1000) |
| Same games: rule-based Minotaur | 10.5 % | 23.7 % (237/1000) |
| Fresh seeds, 1,000 games (seed 1100000): ML | | **31.9 %** (319/1000) |
| Same games: rule-based Minotaur | | 23.3 % (233/1000) |
| Exit accuracy at 50 % of game time | 39.1 % | 95.9 % (majority class: 86.3 %) |

**40 % was not reached.** The progress is real and holds up on fresh seeds:
the ML Minotaur catches about 2.5 times as often as in Phase 4, and 8–9
points more often than the rule-based Minotaur under the same rules. At this
setting the exit rusher's catch rate (40.2 %) equals the ceiling computed
below. Further training rounds stopped helping after round 3
([Training](#training)).

### Rules adopted (`config/game.yaml`)

| Setting | Before | Now | Lever |
|---|---|---|---|
| `game.active_exit` | random (implicit) | **`furthest`** | 2 |
| `minotaur.start_radius` | anywhere (implicit) | **6** cells, straight line, from the middle (12, 12) | 1 |
| `noise.through_walls` | corridors (implicit) | **`false`**: measured, through walls did not help | 3 |
| `player.speed` | 0.6 | **0.81** | 4 |
| `minotaur.speed` | 0.6 | **0.8** | 4 |

The loader now refuses `player.speed <= minotaur.speed` with "the player is
always faster than the Minotaur". The old rules are still available as
`active_exit: random`, `start_radius: null` and `through_walls: false`. New
settings default to the old rules when built in code, so test fixtures are
unchanged. With `active_exit: random` a seed gives exactly the same game as
before (the exit is still drawn before the start cell).

A consequence to be aware of: on the committed level all ten start cells lie
around the middle of the maze. So **"furthest exit" makes exit 1 the active
exit from nine start cells and exit 2 from one; exit 0 is never active.** The
game becomes much more predictable, for human players as well as for the
Minotaur.

### What was tried

All games were against the purposeful bots (`exit_rusher`, `backtracker`).
Training data came from separate seeds (900000 upward), so no evaluation game
was ever a training game. Raw results and scripts:
[`phase4b/exploration/`](phase4b/exploration/README.md).

**1. Grid of the four levers, 72 combinations** (200 games each; a LightGBM
model retrained for every combination on 600 simulated games). The variables:
exit rule (random, furthest), start radius (anywhere, 4, 6), through walls
(off, on), and six speed pairs (Minotaur/player 0.5/0.51, 0.6/0.61, 0.6/0.65,
0.6/0.7, 0.8/0.81, 0.99/1.0).

- The old rules at 0.6/0.61: ML 7.0 %, rule-based 7.5 %.
- The furthest exit with a start radius of 6 lifted both Minotaurs to about
  20–25 %. Best: **25.0 %** ML (furthest exit, radius 6, 0.8/0.81).
- **Through walls made no useful difference:** usually 0 to 3 points either
  way. In 1,000 games at furthest exit, radius 6 and 0.6/0.61 it was
  slightly worse (22.8 % against 24.9 %). A heard run sends the Minotaur hunting after the player's
  last position instead of waiting in front of them.
- **The ML Minotaur added only 0–3 points over the rule-based one.** Its
  model was used only while hunting, a few seconds per game.

**2. Guarding the predicted exit** (now in `mazecore/mazecore/intercept.py`).
While nothing is recent, the ML Minotaur waits at the last cell before the
predicted exit's safe zone instead of cycling all three exits. The cell is on
the player's route from their last observed cell, or from the level's start
cells if it has not observed them. This was +1 to +7 points over plain
interception. 1,000 games each:

| Rules (start radius 6, no through walls) | Rule-based | ML, interception | **ML, guarding** |
|---|---|---|---|
| Furthest, 0.8/0.81 | 21.7 % | 25.5 % | **28.1 %** |
| Furthest, 0.6/0.61 | 21.7 % | 22.2 % | 24.9 % |
| Furthest, 0.6/0.61, through walls | 20.6 % | 21.9 % | 22.8 % |
| Furthest, radius 5, 0.6/0.61 | 19.3 % | 20.4 % | 22.7 % |
| Random exit, 0.8/0.81 | 11.9 % | 13.1 % | 17.1 % |
| Random exit, 0.6/0.61 | 11.6 % | 12.8 % | 19.4 % |

**3. Speed level** (furthest exit, radius 6, guarding, 1,000 games): 0.7/0.71
21.7 %, **0.8/0.81 28.1 %**, 0.9/0.91 23.0 %, 0.99/1.0 20.3 %, 0.8/0.85
21.6 %, 0.8/0.9 22.0 %. Only the ratio matters for who can reach a cell
first. The absolute level changes how the bots' reaction times (the
backtracker's 6-tick retreat) line up with the move schedules. This is a
real effect for these bots, but it may not carry over to human players.

**4. A start-cell planner.** Before any observation, it infers the player's
possible start cells from the Minotaur's own start and plans an interception
over them. It was no better than guarding (26.0 % against 26.5 % in a
200-game screen), so it was not adopted.

**5. Outside the constraint, for reference only.** Even a Minotaur faster
than a walking player (0.8 against 0.6, radius 6) catches only 23–27 % with
the furthest exit and 17 % with a random one (1,000 games). Speed is not what
limits the catch rate.

### Why 40 % is out of reach under these rules

For every start cell and every eligible Minotaur start, these scripts ask: can
the Minotaur reach any cell of the player's route no later than the player?
The Minotaur is given perfect knowledge of the player's start and exit. This
is necessary for any catch of a player who never turns back.

| Furthest exit, radius 6, 0.8/0.81 | Upper bound | Measured (ML) |
|---|---|---|
| A player who only walks | 42 % | |
| The exit rusher's real path, sprints included (exact) | **39 %** | 40.2 % (201/500) |

The exit rusher is already caught as often as the bound allows: 40.2 %
measured against 39 % computed, the same within sampling noise. The
backtracker turns back whenever it sees the Minotaur close by. It is caught
24–26 % of the time (1,000-game runs) against 42 % for a walking player. The overall rate
therefore cannot reach 40 % against these two bots while the player is always
faster. Other radii, exit rules and speed ratios have lower bounds:
[`bound-walking.txt`](phase4b/exploration/bound-walking.txt),
[`bound-exit-rusher.txt`](phase4b/exploration/bound-exit-rusher.txt).

### Is the model the limit? No

An **oracle** that is told the true exit catches **26.8 %**, against 28.1 %
for the trained LightGBM (1,000 games each). Under the furthest-exit rule the
exit is close to known (86 % of games use exit 1). What limits the catch rate
is the geometry and the bots' evasion, not exit prediction. So a different
algorithm could not raise the catch rate either. **LightGBM was kept**: it is
small, it trains in 1 s, and it already beats the majority class by about 10
points at 50 % of game time. Feature schema unchanged
(`7835153e68c62c02`).

### Training

Training data is now simulated under the current rules (`python -m trainer
simulate`; `model/config.yaml` `simulate:` 600 games per purposeful style,
100 per aimless style, seed 900000). The reason is that the Phase 3 dataset
was recorded under the old rules. `train` now refuses any game whose active
exit or Minotaur start breaks the current rules ("played under other rules
than config/game.yaml"). It also checks that labels cover exactly the exits
the rules can choose; under `furthest` that is {1, 2}. So Phase 3 data can no
longer train a model for these rules by mistake.

Round 1 learns from games against the rule-based Minotaur, as in Phase 3.
Each later round learns from games against the previous round's ML Minotaur.
Catch rates are from 1,000 games (seed 500000) and the 60-game fun gate:

| Round | Data played against | Exit accuracy at 50 % | 1,000 games | Fun gate |
|---|---|---|---|---|
| 1 (`model-p4b`) | rule-based | 95.2 % | 29.7 % | 30.0 % |
| 2 | round 1 | 96.5 % | 31.0 % | 31.7 % |
| **3 (`model-p4b-r3`)** | round 2 | 95.9 % | **32.1 %** | **33.3 %** |
| 4 | round 3 | 96.8 % | 30.0 % | 30.0 % |
| 5 | round 4 | 96.8 % | 30.8 % | 33.3 % |
| 6 | round 5 | 95.2 % | 31.0 % | 31.7 % |
| 7 | round 6 | 95.9 % | 30.7 % | 31.7 % |

Rounds 2 to 7 lie within about 2 points of each other, with a standard error
of about 1.5 points per figure: training has plateaued. Round 3 was picked as the best measured. Because it
was picked on these seeds, it was measured again on 1,000 games from seeds
never used for any choice (1100000 upward). It scored **31.9 %**, against
29.4 % for round 1 and 23.3 % for the rule-based Minotaur
([`phase4b/holdout-1000.json`](phase4b/holdout-1000.json)).

### Model `model-p4b-r3`

Trained by `python -m trainer train`, build `p4b-r3`, with the unchanged
LightGBM settings (300 rounds, learning rate 0.05, 15 leaves). It is a
development artifact in the git-ignored `model/artifacts/p4b/round3/`, not
published and not deployed. Full metadata, including the rule settings it was
trained under: [`phase4b/model-p4b-r3-metadata.json`](phase4b/model-p4b-r3-metadata.json).

| | Games | Rows |
|---|---|---|
| Train (purposeful) | 887 | 42,166 |
| Test (purposeful, held out by `game_id`) | 313 | 14,486 |
| Aimless (evaluation only) | 200 | 47,885 |

Accuracy on the 313 held-out games (offline replay, SRS Appendix B):

| Game time | 10 % | 20 % | 30 % | 40 % | **50 %** | 60 % | 70 % | 80 % | 90 % | 100 % | Mean |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `model-p4b-r3` | 94.6 | 94.2 | 95.2 | 95.2 | **95.9** | 96.2 | 97.4 | 98.1 | 98.1 | 99.7 | 96.5 |
| Production (round 2) | 93.6 | 93.3 | 92.0 | 91.7 | 89.8 | 87.5 | 93.0 | 95.2 | 95.2 | 96.5 | 92.8 |
| Nearest exit | 0.0 | 0.0 | 0.0 | 0.0 | 0.3 | 1.0 | 2.6 | 7.0 | 6.1 | 11.8 | 2.9 |
| Aimless bots, `model-p4b-r3` | 90.0 | 86.0 | 82.5 | 85.5 | 85.5 | 83.5 | 85.0 | 85.0 | 85.0 | 80.0 | 84.8 |

The most important features (gain) are the game time, the Minotaur's
distances to the exits, and the row of the first observed cell
(`first_y`). The **nearest-exit
baseline and the 33 % floor (FR-M-18) no longer mean much**. The player
always heads for the furthest exit, so "nearest exit" is wrong by
construction, and always answering exit 1 already scores 86.3 %. The fair
comparison is with that majority answer: 95.9 % against 86.3 % at 50 %.

**A caveat on the test set.** Both purposeful bots are deterministic. Under
these rules a game is fixed by the start cell and the Minotaur's start, which
gives about 300 distinct games per style. The held-out games are therefore
mostly repeats of games also present in training, under different ids. The
accuracy above is optimistic for new players. The catch rates are not
affected: they come from games played live.

### Gates under the Phase 4b rules

| # | Gate item | Status | Evidence |
|---|---|---|---|
| G1 | A push under `model/` deploys a model visible in the UI and Kibana | **PENDING** | Blocked by G3, and by data: `Jenkinsfile.model` still fetches Phase 3 data from Elasticsearch, which `train` now refuses as recorded under other rules. See the decisions below |
| G2 | A model build blocked by a gate | **PENDING** (Jenkins); local evidence only | `trainer verdict` on `model-p4b-r3`: `fun FAIL catch_rate=0.3333`, exit 1 |
| G3 | Catch rate 40–60 % against the purposeful bots | **FAIL** | 33.3 % (20/60) in the fun gate; 32.1 % (1,000 games); 31.9 % (fresh seeds). The 30-game FR-D-23 check gave 43.3 % (13/30), but 30 games are too few to read this way |
| G4 | Beats nearest exit at 50 %, and the 33 % floor throughout | **PASS**, but no longer meaningful | 95.9 % against 0.3 % at 50 %, and all 10 checkpoints above 33.3 %. Against the majority answer (86.3 %) it is also ahead, by 9.6 points |
| G5 | The ML Minotaur catches more often than the rule-based one at identical settings | **PASS** | 33.0 % against 25.0 % (66 against 50 of 200; [`ablation.json`](phase4b/ablation.json)). At 1,000 games 32.1 % against 23.7 % (321 against 237; [`ablation-1000.json`](phase4b/ablation-1000.json)), about 4 standard errors apart. Fresh seeds: 31.9 % against 23.3 % |
| G6 | Fallback with no visible break | **PASS** (tests) | `model/test/test_fallback.py` passes under the new rules. The Docker Compose run of Phase 4 was not repeated |
| Latency | p95 under 20 ms | **PENDING** (HTTP not re-run) | In process p95 0.38 ms per decision with guarding (fun gate games). The HTTP load test against an image was not repeated: no image was built in Phase 4b |

**Sweep (FR-M-20)** under the new rules, 200 games per combination (seed
600000). The player is kept 0.01 faster in every combination:

| Minotaur / player speed | ML (`model-p4b-r3`) | Rule-based |
|---|---|---|
| 0.7 / 0.71 | 21.0 % | 20.5 % |
| **0.8 / 0.81** | **26.0 %** (selected) | 22.0 % (selected) |
| 0.9 / 0.91 | 24.5 % | 21.5 % |

Reports: [`sweep-ml.json`](phase4b/sweep-ml.json),
[`sweep-rule-based.json`](phase4b/sweep-rule-based.json),
[`fun-check.json`](phase4b/fun-check.json).

### Code changes

| Area | Change |
|---|---|
| `mazecore/mazecore/settings.py` | `game.active_exit`, `noise.through_walls`, `minotaur.start_radius`; the player-faster check |
| `mazecore/mazecore/perception.py` | Straight-line hearing when `through_walls` |
| `mazecore/mazecore/spawn.py` | Minotaur start within `start_radius` of the maze's middle; level validation includes it |
| `game/app/rules.py`, `session.py`, `main.py` | Furthest exit; exit and start drawn in the old order for `random`; radius passed to the spawn and the validation |
| `mazecore/mazecore/intercept.py` | The ML Minotaur guards the predicted exit when it would patrol. The rule-based Minotaur is unchanged |
| `model/trainer/simulate.py`, `__main__.py` | `simulate` command; the sweep takes any rule setting and refuses a slower player; ablation reports every rule setting |
| `model/trainer/train.py`, `config.py`, `model/config.yaml` | Refuses data recorded under other rules; labels must be the exits the rules can choose; `simulate:` section with a seed-overlap check; sweep grid with `player_speed` |
| `config/game.yaml` | The adopted rules, above |

### Verification (Phase 4b)

| Check | Result |
|---|---|
| Unit and integration tests | mazecore 357, features 15, game 157, minotaur 28, simbots 48, model 61 passed |
| `python3 -m unittest discover -s elk/test` | 27 passed |
| `ruff check` and `ruff format --check` (mazecore, game, model, minotaur, features) | Clean |

New tests cover:
- the settings, including the player-faster refusal;
- hearing through walls;
- the Minotaur's start around the middle, and its level validation;
- furthest-exit choice and seed order;
- guarding;
- simulated datasets, and the refusal of data recorded under other rules;
- sweep combinations that would make the player slower.

Docker test stages were not re-run.

### Decisions needed (Phase 4b)

1. **The 40–60 % band against these bots.** Under the rule "the player is
   always faster", the bound above rules it out. Options:
   - accept about 32 % and widen the band;
   - let the Minotaur outpace a walking player. This breaks the rule, and
     measured only 23–27 %;
   - change something outside the four levers, such as the level's start
     cells, `min_start_distance`, the time limit or the bots;
   - judge the band with human playtests instead.
2. **Furthest exit makes the game predictable.** Exit 1 is active in 90 % of
   start cells and exit 0 never is. Keep it, or pair it with start cells
   spread across the maze.
3. **SRS changes.** The adopted rules depart from the written requirements:
   - FR-G-03: the exit is "furthest", not uniformly random;
   - FR-G-06 and SRS 4.2: the speeds, and the CR-11 demo's headroom, since
     the Minotaur can no longer pass 0.99 or the player's speed;
   - FR-G-20: the Minotaur starts within 6 cells of the middle;
   - FR-M-03: the ML Minotaur guards the predicted exit instead of patrolling;
   - FR-M-18: the baseline and the floor lose their meaning.

   No SRS change has been made.
4. **Training data for the pipeline.** Phase 3 data no longer fits the rules,
   and `train` refuses it. Either record a new verified dataset under these
   rules with `Jenkinsfile.datagen` (not run here, as the Phase 3 instructions
   require), or switch the Fetch stage of `Jenkinsfile.model` to
   `trainer simulate`. Until then the model pipeline cannot train.
5. **Speed 0.8/0.81 is a peak for these bots.** Neighbouring levels are 5–7
   points lower. Confirm it with human playtests before relying on it.

## Phase 4c: new layout and path prediction

Checked on **2026-12-08**, same machine, working tree still **not committed**.
Everything below ran in process (the real game session, rules, bots and
Minotaur policies; `model/trainer/harness.py`). Nothing touched the cluster,
Docker or Elasticsearch. The Phase 3 dataset, `datasets/exclusions.json`,
`game-datagen` (zero replicas) and the Bronze theme were not touched.

### The request

1. Diversify the start and end points: under Phase 4b's furthest-exit rule
   the same exit was active for most start cells. The maze layout, the
   possible start cells and the exits may change, but the rules stay:
   3 possible exits, many possible start cells, and the active exit is always
   the one furthest from the start. The maze stays 25 × 25.
2. Train the ML Minotaur on the new layout and compare it with the
   rule-based Minotaur.
3. See whether the Minotaur can predict which **path** the player takes, not
   only which exit. Until now, after predicting an exit it always seemed to
   go to one end of that exit's safe zone.
4. Keep training while the catch rate keeps rising. Other (simple) models,
   and other game settings (speed, vision, hearing and so on), are allowed.

### Result

| | Phase 4b (Phase 2 level) | **Phase 4c** |
|---|---|---|
| Start cells per active exit (exit 0 / 1 / 2) | 0 / 9 / 1 of 10 | **4 / 4 / 4** of 12 |
| Fun gate (60 games, seed 400000) | 33.3 % (20/60) | **56.7 % (34/60), PASS** |
| 1,000 games (seed 500000): ML | 32.1 % | **56.7 %** (567/1000) |
| Same games: rule-based Minotaur | 23.7 % | 28.0 % (280/1000) |
| Fresh seeds, 1,000 games (seed 1100000): ML | 31.9 % | **56.9 %** (569/1000) |
| Same games: rule-based Minotaur | 23.3 % | 25.9 % (259/1000) |
| Exit accuracy at 50 % of game time | 95.9 % (majority answer: 86.3 %) | 79.6 % (majority answer: 36.7 %) |

**The catch rate is inside the 40–60 % band** for the first time. Per style
(1,000 games): exit rusher 68.0 %, backtracker 45.4 % (Phase 4b: 40.2 % and
24.0 %). The ML Minotaur catches about twice as often as the rule-based one
under the same rules. About 11 of the 29 points come from path prediction:
with path prediction switched off, the same model catches 46.5 % (45.8 % on
fresh seeds). Training plateaued after round 2 ([Training](#training-1)).

### The new layout

**Why it had to change.** Start cells must be at least 20 moves, 10 turns
and 5 junctions from *every* exit. On the Phase 2 level that left only cells
around the middle of the maze, and from there exit 1 was the furthest for
nine of the ten. A different start selection alone could not fix it: on that
maze every eligible cell had exit 1 or exit 2 as its furthest.

**Search** ([`phase4c/exploration/`](phase4c/exploration/README.md)). 2,000
maze seeds × 21 exit placements, with the generator and validator unchanged:

- With the Phase 2 exit positions, **no** seed gives every exit even one
  eligible start cell under the committed rules.
- 13 layouts give every exit at least 4 eligible start cells. Each was
  scored on how far apart its start cells are, how clearly their furthest
  exit beats the next one, and how long the routes are.

| Seed, exits | Eligible starts per exit | Mean walking distance between starts | Furthest exit's lead over the next | Mean route | Rule-based catch rate (200 games) |
|---|---|---|---|---|---|
| **2238, `[1, 3]` `[21, 1]` `[17, 23]`** | 6 / 27 / 6 | **14.7** | **8.0** moves | **67.1** moves | 28.5 % |
| 2620, `[1, 3]` `[3, 23]` `[23, 19]` | 11 / 8 / 19 | 12.5 | 7.5 | 57.7 | 18.0 % |
| 2181, `[1, 3]` `[3, 23]` `[23, 19]` | 16 / 21 / 11 | 12.5 | 3.7 | 45.7 | 33.5 % |
| 2238, `[3, 23]` `[23, 15]` `[7, 1]` | 7 / 20 / 9 | 12.4 | 6.5 | 63.2 | 30.5 % |

Seed 2238 with a pinwheel of exits, one near a corner of each of the west,
north and south edges, scored best on all three. Its long east-west wall
leaves two ways between the north and south halves, which gives the routes
real choices. The new level, with each start cell marked by its furthest
exit (`a` = exit 0, `b` = exit 1, `c` = exit 2; `A`, `B`, `C` are the exits):

```text
#########################
#...................#B..#
#.#####.###.#####.#.#.#.#
#A....#.....#...#.#.#.#.#
#.#.#.#######.#.#.#.#.#.#
#.#...#.......#...#.#...#
#.#.###.#####.#####.#.#.#
#.#.#...#.....#ccc#.....#
#.#.#.###.#####.#.#####.#
#.......#.....#.#.....#.#
###.###.#.###.#c###b#.#.#
#...#...#.#...#...#...#.#
#.###.#.#.#.###.#.###.#.#
#.....#...#.......#..b#.#
###################.###.#
#...........#a..#.b.#...#
#.###.#####.#a#.#.#.#.###
#...#.......#a#...b.#...#
###.#.#.###.#.#######.#.#
#...#.#.....a.#.......#.#
#.###.#########.#######.#
#...#.....#...#.........#
#.#.###.#.#.#.#.###.#.#.#
#.......#...#....C..#...#
#########################
```

| Start | Cell | Moves to exit 0 / 1 / 2 | Active exit |
|---|---|---|---|
| A, B, C, D | `[15, 7]`, `[16, 7]`, `[17, 7]`, `[15, 10]` | 42–44 / 53–58 / 60–65 | 2 |
| E, F, H, K | `[19, 10]`, `[21, 13]`, `[18, 15]`, `[18, 17]` | 49–61 / 63–73 / 43–55 | 1 |
| G, I, J, L | `[13, 15]`, `[13, 16]`, `[13, 17]`, `[12, 19]` | 68–73 / 61–66 / 31–36 | 0 |

**Level rules.** The thresholds are unchanged (distance 20, 10 turns,
5 junctions, safe-zone radius 2). Three things are new
(`mazecore/mazecore/maze.py`, [`levels/README.md`](../levels/README.md)):

- **a start cell must have one furthest exit.** If it were tied between two
  exits, the furthest-exit rule would be decided by the tie-break. 2 of the
  41 cells that meet the other rules are dropped;
- **the start cells are shared out evenly between the exits.** It is still
  farthest-point selection on walking distance, but each pick comes from the
  exits with the fewest start cells so far. Validation fails with
  `start-balance` if the counts differ by more than one, and with
  `start-furthest-tie` for a tied start;
- **`level.start_cell_count` is 12** (was 10), 4 per exit.

The Minotaur's start rules (within 6 cells of the middle, at least 15 moves
from the player) hold for every start cell, as level validation checks.

### Path prediction

**What the Minotaur did.** With nothing recent, the Phase 4b ML Minotaur
went to the *guard point* of the predicted exit and waited. The guard point
is the last cell before the exit's safe zone on the player's shortest route,
so it is one of the zone's ends. That is the behaviour seen in play.

**What was tried.** Each variant played 1,000 games (seed 500000) with the
round-1 model
([`variants-1000.jsonl`](phase4c/exploration/variants-1000.jsonl)):

| Variant | Catch rate | Backtracker | Exit rusher |
|---|---|---|---|
| Rule-based Minotaur | 28.0 % | 12.4 % | 43.6 % |
| Phase 4b: guard the predicted exit | 41.5 % | 16.2 % | 66.8 % |
| + a LightGBM model of which way the player enters the safe zone | 40.7 % | 14.6 % | 66.8 % |
| + predict a detour around where the player saw the Minotaur | 37.5 % | 8.2 % | 66.8 % |
| Path prediction from the possible start cells | 43.8 % | 19.8 % | 67.8 % |
| **+ meet the player on the predicted path after an old sighting (adopted)** | **47.5 %** | **27.2 %** | **67.8 %** |
| Diagnostic: told the true exit (cheats) | 53.8 % | 39.6 % | 68.0 % |

- **Which way into the safe zone.** Exits have 2 to 4 approach cells. A
  LightGBM model of the approach, given the exit, was 92.0 % right at 50 % of
  game time. That is no better than assuming the shortest route from the last
  observed cell, 92.7 % ([`route-accuracy.json`](phase4c/exploration/route-accuracy.json)).
  The purposeful bots take shortest routes, so at this scale there was
  nothing left to learn. Not adopted.
- **Detours.** The backtracker re-routes around where it saw the Minotaur.
  Predicting that detour sent the Minotaur away from the cells where it
  catches the bot, which halved its backtracker catches. Not adopted.
- **What actually limits it.** In most escapes the Minotaur never saw the
  player at all, for example 75 of 80 backtracker games to exit 0. It was
  waiting at the wrong place, because before the first sighting it knows only
  its own position and the time.
- **Path prediction from the possible start cells.** Under the furthest-exit
  rule each start cell has one exit and, for a player who takes a shortest
  route, one path. The Minotaur knows its own start cell. The game only pairs
  it with player starts at least 15 moves away (FR-G-20), so only some of the
  12 paths are possible, typically 4 to 5. Each tick it also drops the paths
  on which a walking player would now be in its plain sight, since it sees
  nothing. It waits at the cell where the most remaining paths can be met in
  time.
- **Meeting the player.** After a sighting that is no longer recent, the
  Minotaur no longer goes to the end of the safe zone. It dead-reckons the
  player along the predicted path from where it last saw them and goes to
  the first cell it can reach no later than they would. This uses the same
  rule as while hunting. It waits at the end of the safe zone only if no
  cell can be reached in time.

With the final model the before/after is larger, because round 2 was trained
on games against the path-predicting Minotaur:

| `model-p4c-r2` | Seed 500000 | Fresh seeds (1100000) |
|---|---|---|
| Path prediction off (Phase 4b guarding) | 46.5 % | 45.8 % |
| **Path prediction on** | **56.7 %** | **56.9 %** |

How it works is documented in `mazecore/mazecore/intercept.py`. Its memory
gains two optional keys in `"ml"`: `origin`, the Minotaur's start cell, and
`alive`, the start cells still possible. A memory without them, from a pod of
an older build, simply skips path prediction. The path weights use the exit
model's probabilities. `ExitPrediction` now carries them, and
`features/predictor.py` fills them in. The feature schema is unchanged
(`7835153e68c62c02`).

Also tried: weighting the model's exit probabilities by the share of
still-possible start cells per exit. With the round-1 model it added
2–3 points (49.3–50.4 %). With round 2 it added nothing (56.5 % against
56.7 %): the retrained model had learned the same evidence. So no feature was
added.

### Training

Round 1 learns from games against the rule-based Minotaur. Each later round
learns from games against the previous round's ML Minotaur, path prediction
included. Each round uses 600 games per purposeful style and 100 per aimless
style (`trainer simulate`, seed 900000). Catch rates are from 1,000 games
(seed 500000) and the 60-game fun gate
([`rounds.jsonl`](phase4c/exploration/rounds.jsonl)):

| Round | Data played against | Exit accuracy at 50 % | 1,000 games | Fun gate |
|---|---|---|---|---|
| 1 (`model-p4c-r1`) | rule-based | 57.2 % | 47.5 % | 48.3 % |
| **2 (`model-p4c-r2`)** | round 1 | **79.6 %** | **56.7 %** | **56.7 %** |
| 3 | round 2 | 78.3 % | 56.7 % | 56.7 % |
| 4 | round 3 | 78.3 % | 56.4 % | 56.7 % |
| 5 | round 4 | 78.3 % | 56.6 % | 56.7 % |
| 6 | round 5 | 71.9 % | 56.4 % | 56.7 % |
| Rounds 1–3 pooled | all three | 77.3 % | 56.4 % | 56.7 % |

The catch rate rose for one round and then stopped: rounds 2 to 6 are within
0.3 points of each other. Training was stopped there, and round 2 was chosen
as the best measured and the earliest. Because it was chosen on these seeds,
it was measured again on 1,000 games from seeds never used for any choice. It
scored **56.9 %**, against 46.5 % for round 1 and 25.9 % for the rule-based
Minotaur ([`phase4c/holdout-1000.json`](phase4c/holdout-1000.json)).

**Other models**, on the round-2 data
([`alt-models-1000.jsonl`](phase4c/exploration/alt-models-1000.jsonl)):

| Model | Exit accuracy at 50 % | 1,000 games |
|---|---|---|
| **LightGBM, committed settings (15 leaves, 300 rounds)** | **79.6 %** | **56.7 %** |
| LightGBM, 7 leaves | 73.5 % | 56.3 % |
| LightGBM, 31 leaves, 600 rounds | 71.6 % | 58.1 % |
| LightGBM, learning rate 0.1 | 70.3 % | 57.7 % |
| Multinomial logistic regression (numpy/scipy) | 52.1–53.0 % | 46.7–48.0 % |

The larger LightGBM models score 1–1.4 points higher, within the noise of
1,000 games (a standard error of about 1.6 points), and predict the exit
less accurately. Logistic regression is clearly worse. **LightGBM with the
committed settings was kept.**

### Game settings

One change at a time from `config/game.yaml`. For each, a round-1 model was
trained under that setting and played 1,000 games (seed 600000) against both
Minotaurs ([`sweep1.jsonl`](phase4c/exploration/sweep1.jsonl)):

| Change | Rule-based | ML |
|---|---|---|
| **None (committed)** | 24.9 % | **45.7 %** |
| Speeds 0.7 / 0.71 | 23.4 % | 45.5 % |
| Speeds 0.9 / 0.91 | 24.6 % | 43.4 % |
| Speeds 0.8 / 0.85 | 22.3 % | 42.1 % |
| Minotaur start radius 4 / 8 / anywhere | 22.5 / 24.5 / 18.7 % | 43.3 / 44.9 / 33.8 % |
| Hearing radius 10 / 20 / 25 | 21.6 / 26.8 / 28.0 % | 41.8 / 43.2 / 43.1 % |
| Hearing through walls | 37.6 % | 42.4 % |
| Memory 3 s / 8 s | 25.2 / 25.4 % | 45.6 / 45.6 % |
| Sight range 8 | 24.9 % | 44.9 % |

No change beat the committed settings for the ML Minotaur, so **none was
adopted**. Hearing through walls helps the rule-based Minotaur a lot, but it
makes the ML Minotaur leave its ambush to chase noises.

**The exit rusher is at its ceiling.** A Minotaur told the start and the exit
could reach the rusher's real path in time in **69.6 %** of games
([`bound-exit-rusher.txt`](phase4c/exploration/bound-exit-rusher.txt)). The
ML Minotaur catches it in 68.0 %.

### Model `model-p4c-r2`

The same pipeline commands as Phase 4b, run on this machine:
`trainer simulate` → `train` (round 1, build `p4c-r1`), then `simulate
--minotaur-model round1` → `train` (build `p4c-r2`). The file is byte for
byte the exploration's round 2. It is a development artifact in the
git-ignored `model/artifacts/p4c/final/round2/`, not published and not
deployed. Metadata:
[`phase4c/model-p4c-r2-metadata.json`](phase4c/model-p4c-r2-metadata.json).

| | Games | Rows |
|---|---|---|
| Train (purposeful) | 887 (exits 294 / 261 / 332) | 74,144 |
| Test (purposeful, held out by `game_id`) | 313 (exits 107 / 91 / 115) | 27,672 |
| Aimless (evaluation only) | 200 | 45,652 |

Accuracy on the 313 held-out games (offline replay, SRS Appendix B):

| Game time | 10 % | 20 % | 30 % | 40 % | **50 %** | 60 % | 70 % | 80 % | 90 % | 100 % | Mean |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `model-p4c-r2` | 42.2 | 55.6 | 66.1 | 70.0 | **79.6** | 75.1 | 80.2 | 86.9 | 94.9 | 94.2 | 74.5 |
| Nearest exit (and production: rule-based) | 0.0 | 11.8 | 14.7 | 13.1 | 9.9 | 5.1 | 11.2 | 24.6 | 32.3 | 31.9 | 15.5 |
| Aimless bots, `model-p4c-r2` | 45.5 | 40.5 | 43.5 | 44.0 | 37.5 | 37.5 | 42.0 | 45.0 | 42.5 | 45.5 | 42.4 |

Unlike Phase 4b, the exits are now balanced: always answering the commonest
exit scores 36.7 %. The model's 79.6 % at 50 % is a real prediction. The most
important features (gain) are the Minotaur's distances to exits 0 and 2 and
the game time. Before the first sighting, where the Minotaur has been without
seeing the player is the main evidence. The Phase 4b caveat still applies:
both purposeful bots are deterministic, so held-out games repeat training
configurations, and the accuracy is optimistic for human players. The catch
rates are not affected, because they come from games played live.

### Gates under the Phase 4c rules

| # | Gate item | Status | Evidence |
|---|---|---|---|
| G1 | A push under `model/` deploys a model visible in the UI and Kibana | **PENDING** | Needs Jenkins and Minikube. `Jenkinsfile.model` still fetches Phase 3 data, which `train` refuses: it was recorded under other rules and on the Phase 2 maze |
| G2 | A model build blocked by a gate | **PENDING** (Jenkins) | `trainer verdict` on `model-p4c-r2` exits 1 only because the latency gate did not run (`latency MISSING`). The quality, fun and baseline gates pass. No failure was manufactured |
| G3 | Catch rate 40–60 % against the purposeful bots | **PASS** | Fun gate **56.7 % (34/60)**. 1,000 games 56.7 %; fresh seeds 56.9 %; the 30-game FR-D-23 check 56.7 % (17/30) ([`fun-check.json`](phase4c/fun-check.json)) |
| G4 | Beats nearest exit at 50 %, and the 33 % floor throughout | **PASS** | 79.6 % against 9.9 % at 50 % (95 % CI 74.7–83.7 %). 10 of 10 checkpoints above 33.3 % |
| G5 | The ML Minotaur catches more often than the rule-based one at identical settings | **PASS** | 55.0 % against 24.0 % (110 against 48 of 200; [`ablation.json`](phase4c/ablation.json)). 56.7 % against 28.0 % in 1,000 games ([`ablation-1000.json`](phase4c/ablation-1000.json)); fresh seeds 56.9 % against 25.9 % |
| G6 | Fallback with no visible break | **PASS** (tests) | `model/test/test_fallback.py` passes. The rule-based fallback passes the new memory keys through unchanged (`mazecore/test/test_intercept.py`) |
| Latency | p95 under 20 ms | **PENDING** (HTTP not re-run) | In process p95 **0.50 ms** per decision with path prediction (fun gate games). No image was built |

**Sweep (FR-M-20)**, 200 games per combination (seed 600000), with the
player 0.01 faster in each:

| Minotaur / player speed | ML (`model-p4c-r2`) | Rule-based |
|---|---|---|
| 0.7 / 0.71 | **49.5 %** (selected: closest to 50 %) | 27.0 % |
| 0.8 / 0.81 (committed) | 53.5 % | 28.5 % |
| 0.9 / 0.91 | 58.0 % | 29.0 % (selected) |

All three ML rows are inside the band. The rule FR-M-20 picks 0.7/0.71. The
1,000-game settings sweep above found 0.7/0.71 and 0.8/0.81 equal (45.5 %
against 45.7 %). **`config/game.yaml` was left at 0.8/0.81**: see the
decisions below. Reports: [`sweep-ml.json`](phase4c/sweep-ml.json),
[`sweep-rule-based.json`](phase4c/sweep-rule-based.json).

### Code changes

| Area | Change |
|---|---|
| `levels/maze.json` | Regenerated: seed 2238, exits `[1, 3]`, `[21, 1]`, `[17, 23]`. Still 25 × 25, braid ratio 15.70 % |
| `mazecore/tools/generate_maze.py` | `EXIT_CELLS` and `BASE_SEED` from the layout search |
| `mazecore/mazecore/maze.py` | `Maze.furthest_exit`. A start cell must have one furthest exit. Start selection is balanced across exits. New validation codes `start-balance` and `start-furthest-tie`. `summary` reports start cells per exit |
| `config/game.yaml` | `level.start_cell_count: 12`. No other value changed |
| `mazecore/mazecore/intercept.py` | Path prediction: before the first sighting, from the possible start cells (`path_plan`, `still_possible`); after an old sighting, meeting the player on the predicted path. The Phase 4b guard point is now the fallback |
| `features/features/predictor.py` | The prediction carries the class probabilities (`ExitPrediction.probabilities`) |
| `levels/README.md` | The new level, the new start rules, the search |
| `elk/kibana/dashboard-gameplay.ndjson` | Regenerated with `python3 elk/kibana/build_saved_objects.py`: the catch heatmap draws its walls and exits from `levels/maze.json`. No other saved object changed |
| `game/app/session.py`, `frontend/site/game.js` | **The Minotaur is shown when the player escapes.** The `end` message gains `minotaur`: its cell after an escape, `null` otherwise (a catch already shows it). The browser draws it behind the result overlay. Nothing is revealed while the game runs, and the bots never read it, so the catch rates above are unaffected |

Unchanged: the game rules (`game/app/rules.py`), the bots, the feature schema,
the trainer and `model/config.yaml`, the pipelines, Kubernetes, and the rest
of ELK.

### Verification (Phase 4c)

| Check | Result |
|---|---|
| Unit and integration tests | mazecore 365, features 15, game 157, minotaur 28, simbots 48, model 60 passed (1 skipped, as before) |
| `python3 -m unittest discover -s elk/test` | 27 passed, after regenerating the gameplay dashboard for the new walls |
| `ruff check` and `ruff format --check` (mazecore, features, game, model) | Clean |
| `python -m tools.generate_maze --check` and `python -m mazecore.maze` | The file matches seed 2238; the level is valid |
| `docker build -f frontend/Dockerfile --target test .` | Pass (JS tests and `nginx -t`) |
| Escape reveal, end to end (Docker Compose, three exit-rusher games over the WebSocket) | Two escapes: `end.minotaur` was the Minotaur's cell while the last `state` had `null`. One catch: `end.minotaur` was `null` |

New or changed tests cover:
- the new exits and seed;
- the tie rule, checked against an independent BFS;
- the balanced 4/4/4 selection, re-implemented independently in the test;
- the `start-balance` and `start-furthest-tie` validation codes;
- the settings tests on the new level;
- furthest exits 4/4/4 in the game rules and session;
- `possible_exits` = {0, 1, 2};
- the possible player starts for each Minotaur start;
- path prediction at tick 1 and its memory;
- dropping paths it would see the player on;
- exit-probability weights;
- meeting the player after an old sighting;
- the fuzz test, now starting from a Minotaur start cell so that path
  prediction is exercised.

Docker test stages were not re-run.

### Decisions needed (Phase 4c)

1. **The level is a contract.** Every model, chart and dataset is tied to it
   (`levels/README.md`). Consequences:
   - The Phase 3 dataset is for the old maze. `train` already refuses that
     data, because of the rules. Its manifests in `datasets/` are kept as a
     record.
   - **Every model trained on the old maze has been deleted** (2026-12-08):
     - `model-p4b-r3` from `minotaur/model/`, the folder the minotaur image
       bakes in;
     - `model/artifacts/{dev,diag,explore,gatetest,p4b}`.

     Paths to them in the Phase 4 and 4b sections are historical. The
     minotaur service checks a model's feature schema, but not which level
     it was trained on. So `minotaur/model/` is now empty, and an image
     built now serves the rule-based Minotaur until a Phase 4c model is
     placed there.
   - The Kibana catch heatmap now draws the new walls. Catches recorded on
     the old maze will plot over them unless the dashboard is filtered by
     date. The dashboard is re-imported only by a deploy.
2. **Path prediction is tuned to bots that take shortest routes.** Human
   players will take other routes. The Minotaur then falls back on what it
   sees and hears, which is the Phase 4 behaviour. Only a human playtest can
   tell how much of the 29-point gain survives. The start-cell evidence uses
   only public facts: the level, the config, and the Minotaur's own start.
3. **Speed: 0.8/0.81 or 0.7/0.71.** FR-M-20's rule picks 0.7/0.71 (49.5 %
   against 53.5 % in 200 games), but 1,000 games found them equal. Both are
   inside the band. 56.7 % is close to the 60 % ceiling. If human players are
   caught more often than the bots, 0.7/0.71 leaves more room.
4. **SRS changes**, in addition to the Phase 4b list:
   - FR-G-17: 12 start cells, each with one furthest exit, shared out evenly
     between the exits;
   - FR-M-03: with nothing recent, the ML Minotaur waits on the player's
     predicted path. It does not cycle the exits.
   - FR-G-13 and Appendix E: the `end` message reveals the Minotaur's cell
     after an escape.

   No SRS change has been made.
5. **Phase 4b decision 2 is resolved.** The furthest exit no longer makes one
   exit dominant. Decisions 1, 3 and 4 of Phase 4b still stand, with
   different numbers. With the catch rate in the band, decision 1 is now
   about human players rather than the bots.

## Phase 4 integration (2026-12-11)

The game and the model are frozen as committed in `7def85f`. This section
records:

- the infrastructure added to take `model-p4c-r2` through the pipeline
  unchanged;
- the gates reproduced locally against the exact model file;
- what still needs a live run.

The model is never retrained, re-tuned or replaced. Its file is checked by
SHA-256 at every step: `model.txt` is
`fa5c9d9d1e864f23097dfa0e97e40b40e0aa7012161d929849f271fb523918cc`.

### Exit gate, re-checked

| # | Status | Evidence (2026-12-11) |
|---|---|---|
| G1 | **PASS** (live, model build 5, 2026-12-11; re-checked 2026-12-14) | `minotaur-model` #5 (`MODE=promote`) took `model-p4c-r2` through the gates and deployed it. `ops/verify-model.sh model-p4c-r2`: every pod's `model.txt` matches `SHA256SUMS` (`fa5c9d9d…`), `/health` and `/api/info` report `model-p4c-r2`, and Kibana counts its events. See [Live delivery](#live-delivery-2026-12-11-to-2026-12-14) |
| G2 | **PASS** (live, model build 6) | `minotaur-model` #6 (`MODE=train DATA_SOURCE=simulate GATE_TEST=untrained`): quality gate **FAIL**, 36.7 % against production's 45.7 %, visible in the console and the verdict. Build image, Publish and Deploy were skipped; production unchanged |
| G3 | **PASS** (local, reproduced) | Fun gate: **56.67 % (34/60)**, 26 escaped, 0 timeouts, 0 fallbacks |
| G4 | **PASS** (local, reproduced) | Quality at 50 %: **45.69 %** (143/313, 95 % CI 40.3–51.2 %) vs production (rule-based) and nearest exit 1.92 %. Floor: **10/10** checkpoints above 33.3 %. Aimless bots, never trained on: 41.5 % mean |
| G5 | **PASS** (Phase 4c record, not re-run) | 56.7 % vs 28.0 % for the rule-based Minotaur, 1,000 games each (see [Phase 4c](#phase-4c-new-layout-and-path-prediction)) |
| G6 | **PASS** on Docker Compose (Phase 4) and on Minikube (A8, 2026-12-11) | `ops/fallback-test.sh` (`ops/out/fallback-20261211T164402Z`): minotaur scaled to 0 under 12 bot games, 12/12 complete, 770 `fallback` events with reason `error`; restored afterwards |

### Gates reproduced against the exact model file

The pipeline's commands were run locally on a scratch copy of `minotaur/model/`
(`/tmp/mm-p4/model`, same SHA-256), with the trainer image built from this
checkout:

- `simulate`: the evaluation set under `config/game.yaml`. 1,400 games:
  887 train / 313 test / 200 aimless, train/test overlap 0.
- `gates --production <empty>`: production is the rule-based Minotaur, as
  on the cluster today.
- `verdict`, before the latency gate: exit 1, "latency MISSING", as
  designed. It needs all three gates.

| Gate | Result |
|---|---|
| quality (FR-M-10) | PASS: candidate 0.4569 vs production 0.0192 at 50 % |
| baseline (FR-M-18) | PASS: 10/10 checkpoints above the 33.3 % floor |
| fun (FR-M-11) | PASS: catch rate 0.5667, caught 34, escaped 26, timeout 0, fallbacks 0 |

### Latency (FR-M-04, FR-M-12, NFR-01)

The built image `minotaur-maze/minotaur:p4c-reveal` (`model-p4c-r2` baked in)
was run under the pod's limits (`--read-only --cpus 0.5 --memory 192m`), with
the load generator in its network namespace, exactly as `Jenkinsfile.model`
runs it. Each run sent 3,000 recorded decision requests at 10 ticks/s per
game. A timeout (5 s) counts as a failure. "Late" means an answer slower than
one tick (100 ms).

| Concurrent games on ONE pod | p50 | p95 | p99 | max | failures | late | gate |
|---|---|---|---|---|---|---|---|
| 8 (the gate's setting: one pod's share of 40 games on 5) | 2.12 ms | **2.81 ms** | 30.41 ms | 63.50 ms | 0 | 0 | PASS |
| 20 | 1.80 ms | 2.71 ms | 58.60 ms | 86.29 ms | 0 | 0 | PASS |
| 40 (no scaling) | 37.50 ms | **128.57 ms** | 390.27 ms | 395.64 ms | 0 | 294 | FAIL |

The last row is why the HPA matters. A single 0.5-CPU pod cannot serve 40
games inside 20 ms. NFR-01 holds only if the load is spread across at least
5–6 pods. The 40-game cluster test is `ops/load-test.sh` (Phase 5, approval
A5).

*Update, 2026-12-14.* The pod's CPU limit is now 1000m (`6756b7b`). At
40 games on one pod, `minotaur:18` gives p95 162.7 ms at 0.5 CPU and
**5.4 ms at 1.0 CPU**, with no late ticks
([PHASE5_GATE.md](PHASE5_GATE.md#single-pod-latency)). The pipeline's latency
gate keeps 0.5 CPU.

**Full verdict.** `trainer verdict` was run on the metadata recorded after the
8-game latency run, with the same `model.txt` (SHA-256 `fa5c9d9d…`):

- quality, fun and latency: PASS;
- baseline: PASS (10/10);
- **exit 0**.

This is the verdict the pipeline's "Gate verdict" stage computes, at the
pipeline's default latency setting.

**Evidence files.** Git-ignored, kept on the demo machine in
`ops/out/phase4-integration-20261211/`:

- `p4_gates.log`, `p4_latency.log` and `p4_verdict8.log`;
- the scripts that produced them;
- `frozen_baseline.sha256`, the 226-file baseline of the frozen gameplay and
  ML files.

### Pipeline changes for G1 (`Jenkinsfile.model`)

Train mode behaves as before. These were added:

- **`MODE=promote`**, started by hand or by a push that adds or changes
  `model/approved/<version>/`. Its stages:
  - check `model.txt` and `metadata.json` against `SHA256SUMS`;
  - require `model_version` = the directory name, and refuse a gate-test
    candidate;
  - simulate an evaluation set (nothing is trained on it);
  - run the same three gates and verdict;
  - build `minotaur:<version>` (e.g. `model-p4c-r2`) and check that
    `model.txt` inside the image is the approved file, byte for byte;
  - scan, push, deploy (`deploy-model.yml -e model_tag=…`), verify.

  The image tag equals the model's own version, so the UI label and the tag
  agree (FR-G-14).
- **`DATA_SOURCE=simulate`** for train mode. The dataset runs listed in
  `model/config.yaml` (`p3-*`) were recorded under the Phase 3 rules and
  maze, and `trainer train` refuses them for today's rules. The nightly run
  (`MODE=train`, Elasticsearch) will therefore fail at Train until a Phase
  4c dataset is recorded and listed. That is a team decision; nothing was
  changed in `model/config.yaml`. It did fail every night, so the 02:00
  schedule was suspended on 2026-12-14 (`621d84d`, SRS_RECONCILIATION R12).
- **Verify through the Service.** Ten requests to `http://minotaur/health`
  from inside the game pod, all answering the new version. Then the
  `config_hash` of the running game build is compared with the model
  image's:
  - **equal**: wait for `/api/info` to report the model;
  - **different**: the build is **UNSTABLE** with the explanation. Every
    decision falls back with `config_mismatch` until the app pipeline
    deploys a game build with the same configuration.
- Trivy image scan (report only), Vault-aware Ansible, notification with
  the verdict lines.
- `ops/stage-approved-model.sh` copies `minotaur/model/` to
  `model/approved/<version>/` with `SHA256SUMS`. It does not stage or
  commit.

### Ordering constraint (app pipeline fun check)

The app pipeline's FR-D-23 fun check measures the catch rate against the
**production** model. Production is rule-based until G1, and the rule-based
Minotaur catches 28.0 % under the Phase 4c rules. So the app pipeline cannot
deploy Phase 4c gameplay before the model is promoted. The order in
[APPROVALS.md](APPROVALS.md) (promote, then app) resolves this without
changing any threshold.

### ELK (model observability)

No ELK change was needed. The fields the Minotaur dashboard reads already
exist:

- `model_version` on every decision and outcome;
- `model_trained` and `model_deployed` events with the gate values;
- `reason` on `fallback` events.

`model-p4c-r2` appears there from its first deployed decision. Verified
under A9 on 2026-12-11 (387,914 events with `model-p4c-r2`) and again on
2026-12-14.

### Delivery state (2026-12-11, later)

- **Committed, not pushed.**
  - The approved model is in `model/approved/model-p4c-r2/` (commit
    `2739263`): `model.txt` SHA-256 `fa5c9d9d…`, `metadata.json`
    `c9a09df8…`, both equal to `minotaur/model/`.
  - The pipeline, k8s, Ansible, ops and docs work is in `a0bb8bf`..`87b2a57`.
  - The push is approval A1c.
- **Model job prepared.** `ops/out/a2/minotaur-model.config.xml` is
  rendered from the `jenkins` role's template. Its parameters equal
  `Jenkinsfile.model`'s.
  - The job does not exist yet (HTTP 404). Creating it is approval A2.
  - The job's nightly `MODE=train` cannot produce a model: the trainer
    refuses data recorded under other rules before fitting.
- **G1 check.** `ops/verify-model.sh model-p4c-r2` checks, read-only:
  - the image tag;
  - `model.txt` inside every Ready pod against `SHA256SUMS`;
  - `/health` through the Service;
  - `/api/info` through the Ingress;
  - `config_mismatch` fallbacks;
  - Kibana events.

  Against the running build 8 it reports FAIL, as it should (rule-based,
  no model file). G1 is **PENDING APPROVAL** (A1c, A2, A3, A4, A9).

The rest of this list is history. The next section records what happened
when the approvals were given.

### Live delivery (2026-12-11 to 2026-12-14)

All the approvals in [APPROVALS.md](APPROVALS.md) A1 to A11 and A14 were
given. The steps below ran live. Raw consoles and logs are in the
git-ignored `ops/out/` (`ops/out/jenkins/` for the Jenkins consoles).

**Push.** `main` was pushed normally (no force) to GitHub. Each push started
the app job through the webhook.

**Model job (`minotaur-model`).** Created from the `jenkins` role's template
(HTTP 200, 6 parameters, `githubPush` and nightly `0 2 * * *` triggers).
The nightly trigger was removed on 2026-12-14 (`621d84d`); the live job now
has only the push trigger.

| Build | Started by | Mode | Result | What it shows |
|---|---|---|---|---|
| #1 | user | promote | UNSTABLE | Every gate PASS: quality 0.4569 vs 0.0192, fun 0.5667 (34/60), latency p95 2.975 ms, baseline 10/10. `model.txt` in the image is `fa5c9d9d…`. Deployed through Ansible with the vault credential. UNSTABLE by design: the running game build still had the Phase 3 config (`d68fc1a5` vs `711383d1`), so decisions fell back with `config_mismatch` |
| #2 | push | train | FAILURE | A push was judged as "no previous successful build" (UNSTABLE builds do not count) and ran train mode. It failed at Data with ELK down; nothing was trained or deployed. Fixed in `e274b6a` |
| #3, #4 | push | train | NOT_BUILT | The fix: a push that does not touch `model/` does nothing |
| #5 | user | promote | **SUCCESS** | Gates PASS again (latency p95 2.954 ms). After app build 12 had deployed the Phase 4c game config, `/api/info` reports `model-p4c-r2`. `model_deployed`, `model_trained` and `pipeline_run` reached ELK |
| #6 | user | train, `GATE_TEST=untrained` | FAILURE (intended) | **G2**: quality 36.7 % vs 45.7 %, FAIL. No image, no publish, no deploy |

**App job (`minotaur-maze`).**

| Build | Result | What it shows |
|---|---|---|
| #10, #11 | FAILURE | The FR-D-23 fun check measured 30.0 % against the rule-based production Minotaur and refused the Phase 4c game config, as the ordering constraint above predicted. Nothing was deployed. #10 also exposed the `post` bug fixed in `0d4fd83` |
| #12 | UNSTABLE | After model build #1: fun check 56.67 % PASS, deployed, smoke test passed. UNSTABLE only because `app_deployed` could not reach ELK (stopped then) |
| #13, #14 | UNSTABLE | Same reason. #14 deployed the NFR-04 fix (`9ef0ed2`) |
| #15 | **SUCCESS** | With ELK up; `app_deployed` and `pipeline_run` recorded |
| #16–#19 | **SUCCESS** | 2026-12-14: Ansible check-mode fix, gate docs, the AVD-KSV-0108 change, the HPA step, `nginx:1.30-alpine`, the CPU limit |
| #20 | **SUCCESS** | `ea00a2f` (documentation only): the deployed build at project close |

**Deployed state (2026-12-14).**

- `game`, `frontend` and `minotaur` run the latest app build's images
  (`:20`, commit `ea00a2f`, at project close), 2 Ready pods each at rest; HPA 2–10 and
  three PDBs.
- The app pipeline's "Production model" stage copies the model that
  production serves into its `minotaur` image. So each `minotaur:<build>` carries
  `model-p4c-r2`, the same as the `minotaur:model-p4c-r2` image that model
  build #5 deployed. `ops/verify-model.sh` therefore checks the model
  baked into each pod, not the image tag: `model_version` `model-p4c-r2`,
  and `model.txt` `fa5c9d9d…`.
- `/api/info`: `model_version` `model-p4c-r2`.

**Rollback (A7).** `ops/rollback.sh`: `rollout undo` to the rule-based
image, then back to `model-p4c-r2`, about 10 s each.

**Restart on 2026-12-14.** WSL and Docker Desktop had restarted. Recovery
steps:

1. `minikube start`. All pods recovered on the same images.
2. Logstash exited 127. Its single-file bind mount had gone stale, which
   happens after a Docker Desktop restart. `3a15a99` mounts directories
   instead.
3. Four bot games.

After that, `ops/verify-model.sh model-p4c-r2` passed every check,
including 4,086 Kibana events in the last hour.
