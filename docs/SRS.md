# SRS — Minotaur Maze (v2, reduced scope)

Nov 25, 2026 · @suryans · revised 2026-12-14 to match the delivered system (see "Reconciliation applied at project close")

Minotaur Maze is a browser maze game whose monster uses a continuously retrained model to infer which exit the player is running for. This revision cuts roughly half the game and ML scope of v1 while keeping full coverage of all 30 CSE 816 marks, and fixes six design faults that would have failed on demo day.

## What changed from v1

Requirement IDs are never renumbered. A requirement that was removed keeps its ID, marked **Removed**, so the team's shared vocabulary and the traceability matrix stay stable.

| ID | v1 | v2 | Why |
|---|---|---|---|
| FR-G-01 | 5 fixed levels | 1 fixed level, randomised start position each game | No mark counts levels. A randomised start restores variety without a second maze file and stops classmates memorising routes, which would break balance mid-demo |
| FR-G-03 | 3–4 exits | Exactly 3 exits | Keeps the exit-prediction baseline at a constant 33%, so accuracy is comparable across every model version. Also makes the two-routes constraint (FR-G-02) easy to satisfy |
| FR-G-10 | Smoke bomb | **Removed** | One more rule to test and balance, worth no marks |
| FR-G-16 | Leaderboard | **Removed** | Worth no marks and the only reason Redis needed persistence |
| FR-M-02 | Belief map from move-predictor rollout | Interception point on the route from last known position to the predicted exit | The hardest ML in v1 and worth nothing beyond the exit predictor. Interception is hand-written and uses the surviving model |
| 4.1 Models | Exit predictor + move predictor | Exit predictor only; move predictor is an optional stretch behind a config flag | One model carries the whole MLOps loop. It is also the better story: the model recovers the one piece of information the game hides from the Minotaur |
| FR-M-06 | 5,000 cold-start bot games | ~300 games, and only purposeful bots in the training set | 300 games is roughly 75,000 rows, ample for a 3-class classifier. 5,000 would exhaust Elasticsearch on a 16 GB host |
| FR-M-11 | Fun gate over 200 games | Fun gate over 50 games | Same signal, four times faster in the pipeline |
| FR-M-20 | Sweep selects nearest 50% catch rate over a 3×4 grid | Same objective, 2–3 combinations | `abs(catch_rate − 50)` stays the sweep objective. It is explicitly **not** the model promotion criterion — see Section 4.4 |
| FR-M-21 | Per-level speed fallback | **Removed** | Only one level |
| FR-D-12 | HPA on minotaur at 60% CPU | HPA on minotaur at 35% CPU | A lower target makes scaling visible under modest load on one laptop |
| FR-D-13 | HPA on game at 70% CPU | **Removed** | Game pods hold WebSockets and are I/O-bound; CPU never moves, so the HPA would sit at 2 replicas and look broken. One HPA satisfies CR-15 |
| FR-D-14 | Redis StatefulSet with a persistent volume | **Removed** | Nothing left needs it once the leaderboard and state checkpointing are gone. CR-05 is already covered by Deployment, Service, Ingress, HPA, Job and DaemonSet |
| FR-D-18 | 300 s termination grace period | 60 s | At `maxUnavailable: 0` two replicas drain serially, so 300 s makes the zero-downtime demo take over ten minutes |
| FR-D-19 | Redis state checkpointing and client reconnect | **Removed** | Already a stretch goal in v1. Drain-and-finish alone satisfies live patching |
| FR-M-16 | Drift alert posts to Slack or Telegram | Alert writes to an Elasticsearch index and a Kibana panel | On the free Elastic licence the only alerting connectors available are index and server log; Slack, webhook and email all require a paid subscription |
| 6.2 step 7 | Trivy fails the build on critical CVEs | Trivy reports, does not block | Base images acquire new criticals through no fault of ours, which would turn the pipeline red on demo day. gitleaks stays blocking because it is deterministic |
| NFR-01, NFR-03 | 200 concurrent games | 40 concurrent games | What is marked is that pods scale and latency recovers, not the number. 200 is not achievable alongside Minikube, Jenkins and ELK on 16 GB |
| FR-D-06 | Elasticsearch heap 2 GB | Elasticsearch heap 1 GB, Logstash 512 MB | See the RAM budget in Section 7 |
| FR-G-02 | At least two disjoint routes from every start cell to every exit | At least two *distinct simple* routes, which may share intermediate cells; a route ends at its destination exit and never passes through another exit | Team decision during Phase 0, implemented in the level validator (`game/app/maze.py`) and defined in `levels/README.md`. Routes need only differ, not be vertex-disjoint; exits are terminal endpoints, so a route through another exit does not count |

### Added in v2

| ID | Requirement | Why |
|---|---|---|
| FR-G-17 | The player's start cell is chosen at random from a set of valid start cells each game | Restores per-game variety with one level |
| FR-M-22 | If the minotaur service fails or exceeds its deadline, the game server falls back to rule-based hunting for that decision | Protects the demo, and is a genuine resilience talking point |
| FR-M-23 | Feature extraction lives in one shared module imported by both `model/` and `minotaur/` | Train/serve feature skew is the most likely way to silently lose accuracy |
| FR-D-23 | The app pipeline runs a 30-game fun check when `config/game.yaml` changes, and fails the build if the catch rate leaves the band | Lets the fun gate be demonstrated in two minutes without waiting for a training run |
| FR-D-24 | `config/game.yaml` is baked into the image at build time, never mounted as a ConfigMap | Ties settings to the build number, so every log event's `build` field identifies exactly which game dynamics produced it |
| Appendix B `http_request` | Services log one `http_request` event per request (health probes excluded); game-only common fields are required on game events only | Gives the Phase 1 placeholder real events to show in Kibana (CR-06, CR-12), and feeds the Platform dashboard's requests-per-pod and errors-by-service panels (Section 8.2) |

### Changed at the start of Phase 2

Team decisions D1–D8 from the Phase 2 readiness review. They define the contracts that the game, Minotaur service, frontend and sim bots share before any of them is built. Existing IDs keep their meaning. Where an ID is amended, the new text replaces the old.

| ID | Before | Now | Why |
|---|---|---|---|
| FR-G-04 | Acceptance: the request schema has no active-exit field | The minotaur service also **rejects** any request field not listed in Appendix D. An active exit, or the player's position while unseen, cannot be sent even by mistake | A missing field can be added by accident. A rejected field fails loudly, and a test can prove it |
| FR-G-06 | The player moves one cell per tick; 2 running | The player moves on the ticks `player.speed` schedules (0.6: 6 cells/s walking, 12 running), the same scheduler as the Minotaur's. After the first playtest the same change set also tuned two values in `config/game.yaml` and `levels/`: hearing radius 6 → 12 cells, and the maze 35 × 35 → 25 × 25. A second playtest set the Minotaur's speed 0.8 → 0.6, equal to the player's, and the hearing radius 12 → 15 | Requested after the first playtest. One cell per tick (10 cells/s) gave no way to make the player slower without slowing the Minotaur too; in bot games the purposeful bots were never caught |
| FR-G-09 | The Minotaur moves at 1 cell per tick | It moves at most 1 cell per tick, on the ticks scheduled by `minotaur.speed` (at most 1.0, starting at 0.8). The decision API is unchanged | CR-11's demo pushes a faster Minotaur. At a fixed 1 cell per tick there was nothing faster to push, and one move per decision cannot exceed it |
| FR-G-11 | A game ends in a win or a loss | A game can also end in a `timeout` (FR-G-18) or be `abandoned` (FR-G-19). Win and loss are unchanged | Without a time limit, a game can run forever: a player resting in a safe zone, a bot circling a loop, or a closed browser tab. That would also hang the pipeline integration test |
| FR-G-12 | No message protocol specified | The WebSocket protocol is Appendix E | The frontend, the game server and the sim bots must speak exactly the same protocol |
| FR-G-14 | Acceptance: both version labels match the deployed image tags | The build label matches the deployed build. The model label shows the minotaur service's `model_version`: `rule-based` in Phase 2 | The rule-based Minotaur has no model image tag to match |
| FR-G-18 | — (new) | Time limit, from `game.max_duration_seconds`: 45 s, at least 10 s shorter than the 60 s drain (FR-D-18) | See FR-G-11. A game must always fit inside the drain, or a rollout would cut it off |
| FR-G-19 | — (new) | A game whose player disconnects or breaks the protocol ends as `abandoned`, at the next tick boundary without applying that tick. A server that is shutting down drains: games in progress finish, and only one still running when the process must exit is abandoned | Client reconnect was removed with FR-D-19, so a disconnected game can never resume. Drain-and-finish is how FR-D-18 and CR-16 keep players connected through a rollout |
| FR-G-20 | — (new) | The Minotaur starts on a random cell outside every safe zone, with a neighbour it may enter, at least `minotaur.min_start_distance` from the player's start | The Minotaur's start was left to the caller. It is balance-relevant, so it belongs in `config/game.yaml`. The neighbour guarantees it always has a legal move |
| FR-M-03 | "No recent sighting or noise" | "Recent" means within `minotaur.memory_seconds` | An undefined window cannot be tested or tuned |
| FR-M-18 | "Nearest exit" undefined | Scored offline from what the Minotaur knew, with the same rule as the live baseline (Appendix B, "Offline scoring") | Live and offline accuracy must be comparable. The player's hidden position would make the baseline unfairly strong |
| FR-M-22 | Fallback on an error or a missed deadline | Also on an **illegal move** (one the game rules reject, such as a move into a wall or safe zone, or standing still past the anti-camping limit) and on a **configuration mismatch**. New `fallback.reason` values `illegal_move` and `config_mismatch`. A last resort covers a failing fallback | The game server must keep playing whatever the service returns. Each failure is distinct and worth seeing separately on the dashboard |
| FR-M-24 | — (new) | The minotaur service implements the stateless decision API in Appendix D, including a `config_hash` check | The API was a shared contract (Build Plan, "Two contracts") with no written definition. Both images bake their own configuration, and a rollout briefly pairs different builds |
| Appendix A | — | New `mazecore/` package, shared by `game/`, `minotaur/` and `simbots/` | One implementation of the maze, the movement rules, perception, the event envelope and the rule-based Minotaur. The FR-M-22 fallback and the remote service therefore cannot behave differently |
| Appendix B `game_end.result` | `escaped`, `caught` | Adds `timeout` and `abandoned` | FR-G-18, FR-G-19 |
| Appendix B `fallback.reason` | `error`, `deadline` | Adds `illegal_move` and `config_mismatch` | FR-M-22 as amended |
| Appendix B `prediction_outcome` | Emission time undefined | Exactly ten events per game, written when the game ends, at 10 %, 20 % … 100 % of game time. `model_version` and the new `from_fallback` identify the decision evaluated | One unambiguous cadence for live accuracy per model version (FR-M-16), without fallback decisions mixed in. FR-M-10 and FR-M-18 do not read these events. They are scored offline by replay, with the same rule |
| Appendix B `game_start`, `step` | No Minotaur position | `game_start` adds `minotaur_start` and `minotaur_seen`. `step` adds `minotaur_x`, `minotaur_y` and `minotaur_heard` | The offline replay must rebuild exactly what the Minotaur knew. These fields are logged only, never sent to the Minotaur or to a client |
| Appendix B `minotaur_decision` | Model fields assumed a model | The rule-based Minotaur fills `predicted_exit` with the "nearest exit" baseline (FR-M-18). `exit_confidence` and `intercept_cell` are `null` | Lets Phase 2 produce real `prediction_outcome` events without any ML, and records the baseline's live accuracy |
| Appendix B `app_deployed` | Transport unspecified | One event per deployed image, sent by the deploy stage to a localhost-only Logstash HTTP input | Pipeline events are not written by a pod, so Filebeat never sees them |
| Appendix B | All events assumed to exist at once | The table "When each event type first appears" records which phase first produces each event | `model_trained` and `model_deployed` come from the model pipeline (Phase 4). They are verified then, never simulated earlier |

### Changed in Phase 3

Proposed with the Phase 3 data and dashboards work (`docs/PHASE3_GATE.md`). Gameplay rules are unchanged.

| ID | Before | Now | Why |
|---|---|---|---|
| Appendix B `pipeline_run` | — (new) | One event per run of the app pipeline, whatever its result, posted by the `Jenkinsfile`'s `post { always }` step to the same localhost-only Logstash input as `app_deployed`. Fields: `job`, `result` (SUCCESS, UNSTABLE, FAILURE, ABORTED), `duration_s`, `commit`, plus the common `build` | The Delivery dashboard needs builds "with outcome" (Section 8.2). `app_deployed` only records successful deploys |
| Game server `GAME_TIME_SCALE` | Ticks are always 100 ms apart | Optional environment variable, 1–10, default 1. It shortens only the wall-clock wait between ticks. Every rule is counted in ticks, so the events of a game are the same at any scale, apart from timestamps. Only the `game-datagen` Deployment sets it (4) | The cold-start dataset (Build Plan, Phase 3) needs hundreds of bot games without waiting 45 s each. Players' games always run at 1 |
| Section 6.6 | Three Deployments | Adds `game-datagen`: the game image with `GAME_TIME_SCALE=4`, `replicas: 0`, not in the Ingress, scaled up only by the manual `Jenkinsfile.datagen` job | Bot-data generation must never slow or interrupt the human-playable deployment |
| Section 8.1 step 3–4 | Indices and 30-day retention unspecified in detail | One index template per event family (`minotaur-game-*`, `minotaur-ai-*`, `minotaur-pipeline-*`) plus `minotaur-alerts`, all under the ILM policy `minotaur-30d`. A daily index's age is taken from the date in its name. Logstash gives each document a content-derived id, so a line shipped twice is stored once | Retention that is attached to every index, and ingestion that cannot double-count a game |

### Documentation corrections, Phases 4–6 (2026-12-14)

Corrections of fact only: each row describes behaviour that is already implemented, committed and verified, and none changes what a requirement asks for. Proposed changes that would change a requirement are listed, undecided, in `docs/SRS_RECONCILIATION.md`. Where a row amends text, the new text replaces the old.

| ID | Before | Now | Evidence |
|---|---|---|---|
| Section 3.2 | Starting values only | Adds the values committed in `config/game.yaml` after the sweeps and playtests. The starting values stay, as the record of where tuning began | `config/game.yaml`; Phase 4c sweep (`docs/PHASE4_GATE.md`) |
| Appendix E `end` | Fields `result`, `tick`, `duration_s`, `exit_used`, `catch_cell` | Adds `minotaur`: the Minotaur's cell after an escape, otherwise `null`. Nothing is revealed while a game runs (FR-G-13 unchanged) | `game/app/session.py` `end_message` |
| Section 5, Appendix D, CR-15 (load balancer 2) | Decisions go through the minotaur Service | Decisions go through ingress-nginx, which balances each request round robin over the Ready minotaur pods (the endpoints of the minotaur Service). The game server reuses keep-alive connections, and kube-proxy balances connections, so pods added by the HPA got almost no decisions | `k8s/minotaur-decide.yaml`; NFR-04 load tests (`docs/PHASE5_GATE.md`) |
| FR-M-13, FR-G-14 | Model image tagged `model-<build>`; model label `model-<build>` | A trained model: `model-<build>`. An approved model promoted unchanged (`Jenkinsfile.model`, `MODE=promote`): tagged with its own `model_version`, e.g. `model-p4c-r2`. In both cases the UI model label equals the deployed model's `model_version` | Model build 5; `ops/verify-model.sh` |
| FR-M-14, Section 6.3 | Runs on a push that changes `model/` | Also on a push that changes `features/` (the shared feature module, FR-M-23). A push that adds or changes `model/approved/<version>/` runs the promote mode instead of training | `Jenkinsfile.model`, Checkout stage |

The FR-M-13 and FR-M-14 rows do more than correct a fact: they add a case to each requirement's text (a promoted model's tag; two more trigger paths). The exact wording and what it implies are in `docs/SRS_RECONCILIATION.md` (R10, R11). The project owner confirmed both on 2026-12-14.

### Decisions recorded by the project owner (2026-12-14)

| ID | Decision | Effect |
|---|---|---|
| NFR-04 | Verified over a sustained load run of at least 10 minutes, with the whole-run ±20 % criterion unchanged | Met: +13.9 % and +16.3 % over two runs of about 13 minutes. A shorter run can fail, because the starting pods carry the whole load for the 23–38 s before the HPA has scaled up (`docs/PHASE5_GATE.md`) |
| FR-M-14 (02:00), Section 6.3 | The nightly schedule stays suspended. The production model stays `model-p4c-r2`; automatic replacement by a nightly model is not authorised | FR-M-14's 02:00 run is **not met**, by decision. Push-triggered builds still run |

### Reconciliation applied at project close (2026-12-14)

At the project owner's instruction, the requirements below were reworded to describe the delivered, frozen system. Unlike the corrections above, several of them **change what the requirement asks for**; each one is listed so it can be reviewed or reverted. The reasons and the earlier wording are in `docs/SRS_RECONCILIATION.md` (item numbers in brackets).

| ID | Was | Now |
|---|---|---|
| FR-G-03 (R1) | One exit chosen at random as active | The exit furthest from the player's start cell is active (`game.active_exit: furthest`); it still varies from game to game |
| FR-G-06 (R2) | — | Adds: the player is always faster than the Minotaur; the loader rejects `player.speed <= minotaur.speed` |
| FR-G-17 (R3) | Random from a set of valid start cells | Random from 12 valid start cells, each with a single furthest exit, shared 4/4/4 between the exits |
| FR-G-20 (R4) | Anywhere outside the safe zones, far enough from the player | Adds: within `minotaur.start_radius` (6) cells of the maze centre |
| FR-M-03 (R5) | The Minotaur patrols when nothing is recent | The ML Minotaur moves to the player's predicted path; the rule-based Minotaur patrols |
| FR-M-07, Section 6.3 (R7) | Train from Elasticsearch step events | From Elasticsearch dataset runs, or from games simulated under the committed `config/game.yaml`; the metadata records which |
| FR-D-03, Appendix C (R18) | `ngrok.service` as in Appendix C, installed by the `jenkins` role | The unit running on the demo machine; the role verifies it and can install the Appendix C variant (opt-in) |
| FR-D-15, CR-05 (R13) | The trainer runs as a Kubernetes Job | The trainer runs as a container in the model pipeline |
| NFR-05 (R14) | Zero dropped games | Zero games in progress dropped; a new game refused by a draining pod (close 1013) is reported separately |
| NFR-12, Section 7.1 (R17) | Within 13 GB | Within the WSL VM on the 16 GB host (7.4 GiB by default), measured with everything running |
| Section 6.2 step 13 (R20) | Notify the result | In the build log and an archived `notification.json`; by Telegram when configured |
| CR-11, Section 10.3 (R21) | A visibly faster Minotaur | A measured balance change (0.7/0.71: a visibly slower Minotaur, catch rate 49.5 %) |

## 1. Introduction

### 1.1 Purpose

This document is the single reference for the team, the TA and the evaluators. It defines what the system must do, how it is built and operated, and where each CSE 816 requirement is satisfied (Section 9).

### 1.2 Scope

In scope:

- A single-player, grid-based maze game played in the browser: one fixed braid maze, fog of war for the Minotaur, three exits of which one is secretly active, and a randomised start cell.
- A Minotaur that hunts by sight and sound and uses one learned model to infer the player's target exit.
- An automated MLOps loop: telemetry → training → quality, fun and latency gates → versioned model image → rolling deployment → accuracy and drift monitoring → scheduled retraining.
- A complete DevOps toolchain: Git/GitHub, Jenkins, Docker, Docker Compose, Docker Hub, Ansible, Kubernetes, Ansible Vault and the ELK Stack.

Out of scope: user accounts and passwords, multiplayer, mobile clients, sound effects, a physics engine, a leaderboard, persistent game state, and production cloud hosting. The system runs on a local Kubernetes cluster (Minikube).

### 1.3 Definitions

| Term | Meaning |
|---|---|
| Active exit | The one exit of three that lets the player win: the exit furthest from the player's start cell. Shown to the player, hidden from the Minotaur |
| Braid maze | A maze with some walls removed so loops exist and no single corridor is a bottleneck |
| Fog of war | The rule that the Minotaur knows the player's position only through line of sight or noise |
| Quality gate | A pipeline check that blocks a new model unless it predicts better than the production model and better than its baseline |
| Fun gate | A pipeline check that blocks a new model unless its catch rate against the sim bots stays between 40% and 60% |
| Sim bots | Scripted player bots with distinct habits, used for training data, gates and load tests |
| Purposeful bot | A sim bot that actually heads for an exit, and whose games are therefore valid training data |
| HPA | Kubernetes Horizontal Pod Autoscaler |
| ELK | Elasticsearch, Logstash and Kibana |

Requirement ID prefixes: **FR-G** gameplay, **FR-M** Minotaur and MLOps, **FR-D** DevOps, **NFR** non-functional, **CR** course requirement.

### 1.4 References

- CSE 816 Software Production Engineering, Final Project Guidelines and Evaluation Criteria (30 marks).
- IEEE 830-1998, Recommended Practice for Software Requirements Specifications (structure only).

## 2. Overall description

The product is a set of containerised services on Kubernetes, delivered by Jenkins and observed through ELK, with the game acting as both the user-facing application and the data source for the model.

### 2.1 Product perspective

The system is new and self-contained. Players use a web page; the game server owns all game rules and calls a separate Minotaur service for every Minotaur decision. Gameplay events are logged to Elasticsearch, where they serve both as monitoring data and as training data for the next model.

### 2.2 User classes

| User | Goal | Interface |
|---|---|---|
| Player | Reach the active exit without being caught | Browser game page |
| Developer | Change game code, the level, balance settings or model settings and see them deployed automatically | GitHub, Jenkins |
| ML engineer | Retrain, evaluate and promote Minotaur models | Model pipeline, Kibana model dashboard |
| Operator / evaluator | Watch health, load, scaling and model behaviour | Kibana, kubectl |

### 2.3 Operating environment

- **Host:** one laptop with at least 16 GB RAM and 4 CPU cores, Ubuntu 22.04 or later.
- **Kubernetes:** Minikube at 6 GB and 4 CPUs, with the metrics-server and NGINX Ingress addons enabled.
- **ELK:** Elasticsearch, Logstash and Kibana 8.x via Docker Compose outside the cluster; Filebeat as a DaemonSet inside it.
- **Browser:** current Chrome or Firefox.
- **Languages:** plain JavaScript (canvas frontend), Python 3.11 (game server with FastAPI WebSockets, Minotaur service, trainer, sim bots).

### 2.4 Design constraints

- Only the tools named in the course guidelines are used, so no tool substitution has to be justified. The one judgement call is Ansible Vault in place of HashiCorp Vault, justified in the README under the guidelines' "equivalent tools" clause.
- No plaintext secret may appear in the Git repository, Jenkinsfiles, Dockerfiles or Kubernetes manifests.
- Every image is tagged with the Jenkins build number. The tag `latest` is never deployed.
- `config/game.yaml` is baked into the image at build time (FR-D-24), so balance settings and build number always agree.
- The game server is authoritative. The browser sends inputs only and never decides game outcomes.
- Players cannot change any balance setting. Difficulty is a deployed artefact, not a user preference — if players could choose it, the fun gate would measure nothing and training data would mix inconsistent game dynamics.
- Minotaur decisions are computed server-side and called once per tick, so load grows with the number of active games. This is deliberate: it is what makes the Minotaur tier CPU-bound enough for HPA scaling to be a real demonstration rather than a staged one.

### 2.5 Assumptions and dependencies

- GitHub reaches Jenkins through an ngrok HTTP tunnel that forwards webhook traffic to Jenkins on `localhost:8080`. The tunnel uses the ngrok account's static dev domain, so its public URL is stable across restarts.
- Docker Hub is reachable from the host and from the cluster.
- Before human players exist, purposeful sim bots generate the cold-start dataset.
- Players during the demo are classmates on the same network, so latency stays low.

## 3. Functional requirements — gameplay

The game is one grid maze in which the player must reach the single active exit among three while a Minotaur that cannot see through walls hunts them.

| ID | Requirement | Acceptance criterion |
|---|---|---|
| FR-G-01 | The system shall provide one fixed level: a braid maze on a grid of at least 25×25 with 10–20% of walls removed | The level loads from a versioned file in the repo |
| FR-G-02 | Every exit shall be reachable from every valid start cell by at least two distinct simple routes. A route is a sequence of orthogonal moves through walkable cells that visits no cell twice. It terminates at its destination exit, the first time it reaches it, and never passes through either of the other two exits. Two routes are distinct if their cell sequences differ; they may share intermediate cells | The level-validation test passes: for every valid start cell and each of the 3 exits, with the other two exits treated as blocked, at least two distinct simple routes ending at that exit are found. A start cell with only one such route, or none, to any exit is rejected |
| FR-G-03 | The level shall have exactly 3 exits; one is chosen as active at game start: the exit furthest from the player's start cell (`game.active_exit: furthest`). Because start cells are shared equally between the exits (FR-G-17), the active exit varies from game to game | The active exit varies across 100 games and is always the exit furthest from that game's start cell |
| FR-G-04 | The active exit shall be shown to the player and never sent to the Minotaur service | The Minotaur API request schema (Appendix D) has no active-exit field, and the service rejects a request carrying any field the schema does not list |
| FR-G-05 | Every exit shall have a safe zone of 2 cells the Minotaur cannot enter | Movement test rejects Minotaur moves into any safe zone |
| FR-G-06 | The player moves with the arrow keys on the ticks that `player.speed` schedules, exactly as the Minotaur's speed is scheduled (Section 4.2): one cell per move, or `player.run_speed` cells while holding Shift. The player is always faster than the Minotaur: the configuration loader rejects `player.speed <= minotaur.speed` | Movement unit tests pass. A configuration with `player.speed <= minotaur.speed` is rejected. At speed 0.6 the player moves on exactly 3 of every 5 ticks |
| FR-G-07 | Running shall create noise the Minotaur hears within `noise.hearing_radius` cells (15); walking creates none | Noise events appear only while running |
| FR-G-08 | The Minotaur shall see the player only along an unobstructed straight corridor | Line-of-sight unit tests pass |
| FR-G-09 | The Minotaur moves at most 1 cell per tick, on the ticks that `minotaur.speed` schedules (Section 4.2), and may not stay still for more than 3 seconds | Anti-camping test passes. At speed 0.8 the Minotaur gets a move on exactly 4 of every 5 ticks, and at 1.0 on every tick |
| FR-G-10 | **Removed** — smoke bomb | — |
| FR-G-11 | The game ends in a win when the player reaches the active exit, or a loss when the Minotaur reaches the player's cell. It can also end in a timeout (FR-G-18) or be abandoned (FR-G-19) | End-state unit tests pass |
| FR-G-12 | The server runs the game loop at 10 ticks per second and broadcasts state over WebSocket using the protocol in Appendix E | Clients receive 10 updates per second ±10% |
| FR-G-13 | The player sees the whole maze layout and the active exit, but sees the Minotaur only when it is in line of sight | Rendering test with a fixed seed |
| FR-G-14 | The UI shows game timer, build version and Minotaur model version | The build label matches the deployed build number. The model label matches the `model_version` the minotaur service reports: `rule-based` in Phase 2, and from Phase 4 the deployed model's version: `model-<build>`, or an approved model's own version (FR-M-13) |
| FR-G-15 | A player enters a nickname to start; no account or password is required | Game starts with nickname only |
| FR-G-16 | **Removed** — leaderboard | — |
| FR-G-17 | The player's start cell shall be chosen at random each game from 12 valid start cells (`level.start_cell_count`), each at least 12 cells from every exit and each with a single furthest exit, shared equally (4/4/4) between the three exits | Start cell varies across 100 games; FR-G-02 holds for every one of them |
| FR-G-18 | A game still in progress after `game.max_duration_seconds` ends as a `timeout`. The limit is counted in ticks: `round(max_duration_seconds × tick_rate)`. If the tick that reaches the limit also produces an escape or a catch, that result stands. `max_duration_seconds` must be at least 10 s shorter than the game pods' termination grace period (FR-D-18), so that a game in progress always finishes during a drain | A game in which neither side can reach the other ends as `timeout` on exactly the limit tick; escapes and catches before it are unaffected. A test checks `config/game.yaml` against `k8s/game.yaml` |
| FR-G-19 | If the player's connection closes before the game ends (a disconnect, or a protocol violation that makes the server close the connection, Appendix E), the game ends as `abandoned` at the next tick boundary. That tick is not applied: no `step` event or `state` message is produced for it. A game server that is shutting down (FR-D-18) stops accepting new games and lets games in progress play to their normal end. Only a game still in progress when the process must exit is abandoned, in the same way. No game is left running without a player | Closing the socket mid-game produces exactly one `game_end` with `result: abandoned` within one tick, and exactly `duration_s × tick_rate` `step` events. A game in progress during a `game` rollout finishes with its normal result |
| FR-G-20 | The Minotaur's start cell shall be chosen at random each game from the walkable cells outside every safe zone that have at least one neighbour the Minotaur may enter and are at least `minotaur.min_start_distance` moves, by shortest walkable path, from the player's start cell, and, when `minotaur.start_radius` is set (6), within that many cells of the maze centre | Over 100 games, every Minotaur start is valid and far enough from the player. Level validation fails if any start cell has no eligible Minotaur start |

The tick rate, ranges and timings above are starting values. They are tuned by the settings sweep (FR-M-20) and recorded in `config/game.yaml`, so a balance change is a normal commit through the pipeline.

### 3.1 Who knows what

Both sides know the map and neither knows exactly where the other is. The only asymmetry is the active exit, which is what keeps the game winnable.

| | Maze layout | All exit locations | Which exit is active | Opponent's position |
|---|---|---|---|---|
| Player | Yes, whole map | Yes | Yes | Only in line of sight |
| Minotaur | Yes, whole map | Yes | No | Only by line of sight or by hearing the player run |

That last cell is the whole point of the project: the active exit is the one fact the Minotaur is denied, and the model exists to infer it from how the player moves.

### 3.2 Balance

Difficulty is controlled by game settings, not by the model. The model makes the Minotaur as good as possible at inferring the target exit; the settings below then bring the catch rate to about 50%.

| Setting | Starting value | Committed value (`config/game.yaml`, `levels/maze.json`) | Effect of raising it |
|---|---|---|---|
| Minotaur speed (`minotaur.speed`, moves per tick, at most 1.0, Section 4.2). Kept below 1.0 so the CR-11 demo can raise it | 0.6, the same as the player | 0.8 | Harder for the player |
| Minotaur sight range | Whole straight corridor | Whole straight corridor (`sight_range: null`) | Harder |
| Hearing radius for running | 15 cells | 15 cells, not through walls | Harder |
| Player speed (`player.speed`, moves per tick, at most 1.0) | 0.6 | 0.81 | Easier |
| Player running speed | 2 cells per move | 2 cells per move | Easier |
| Safe-zone radius around exits | 2 cells | 2 cells | Easier |
| Walls removed (braid ratio) | 10–20% | 15.70 % | Easier — more escape routes |
| Minimum start distance from any exit | 12 cells | 20 (`level.min_start_distance`) | Harder |
| Minotaur memory: how long a sighting or noise counts as recent (FR-M-03) | 5 s | 5 s | Harder |
| Minimum Minotaur start distance from the player (FR-G-20) | 15 cells | 15 cells | Easier |
| Game time limit (FR-G-18). At least 10 s shorter than the 60 s drain (FR-D-18) | 45 s | 45 s | Easier: more time to find another route |

Settings are chosen by the sweep (FR-M-20), then checked against real human games in Kibana after each playtest session.

## 4. Functional requirements — Minotaur AI and the MLOps loop

The Minotaur learns only to infer the player's target exit. Its hunting is hand-written logic that consumes that inference, so training is plain supervised learning that runs in seconds on a CPU. **There is no reinforcement learning and no learned policy.**

### 4.1 The model

| Model | Predicts | Inputs | Label | Algorithm |
|---|---|---|---|---|
| Exit predictor | Which of the 3 exits the player is heading for | Player x/y, change in distance to each exit over the last 8 ticks, ticks elapsed, whether running, whether the Minotaur was seen or heard recently | The active exit of that game | LightGBM 3-class classifier |

About 300 purposeful bot games produce roughly 75,000 rows across ~15 feature columns. Training is a single `fit()` call taking under a second on a laptop CPU.

A **move predictor** (next move at a junction) remains specified as an optional stretch behind a flag in `model/config.yaml`. If it is built, it refines the interception point in FR-M-02. Nothing depends on it.

### 4.2 Hunting behaviour

| ID | Requirement |
|---|---|
| FR-M-01 | When the player is in sight, the Minotaur shall chase them using A* pathfinding. No model is involved |
| FR-M-02 | When the player is out of sight, the Minotaur shall ask the exit predictor for the most likely target exit, compute the route from the player's last known position to that exit, and move to an interception point on that route ahead of the player's expected progress |
| FR-M-03 | With no recent sighting or noise, the ML Minotaur shall move to the player's predicted path (path prediction, `mazecore/intercept.py`); the rule-based Minotaur shall patrol between the three exits, outside their safe zones. A sighting or noise is recent for `minotaur.memory_seconds` after it was observed |
| FR-M-04 | Each decision shall return in under 20 ms at p95 |
| FR-M-05 | Every response shall include the model version that produced it |
| FR-M-22 | If the minotaur service returns an error, exceeds a 50 ms deadline, returns a move the game rules reject (an illegal move), or refuses the request because its gameplay configuration differs (Appendix D), the game server shall fall back to rule-based hunting for that decision and log a `fallback` event with `reason` `error`, `deadline`, `illegal_move` or `config_mismatch`. If the fallback itself fails, the Appendix D last resort applies |
| FR-M-24 | The minotaur service shall implement the stateless decision API in Appendix D. Any pod can answer any decision, because everything a decision needs is in the request |

FR-M-22 means the rule-based Minotaur built in Phase 2 is never thrown away: it is retained as the ablation baseline (FR-M-19) *and* as the production circuit breaker. It lives in `mazecore/` (Appendix A). The minotaur service and the game server's fallback import the same code, and the `config_hash` check (Appendix D) ensures they run with the same configuration. A fallback decision is therefore exactly the decision the rule-based service would have made.

**The rule-based Minotaur (Phase 2).** It has the same three modes as the ML Minotaur. Only `hunt` differs, because there is no exit predictor:

| Mode | When | Rule-based behaviour |
|---|---|---|
| `chase` | The player is in sight now (FR-M-01) | A* towards the player's cell over the cells the Minotaur may enter. If the player stands inside a safe zone, the target becomes the nearest cell the Minotaur may enter |
| `hunt` | Not in sight, but a sighting or noise is recent (FR-M-03) | A* towards the most recent sighting or noise cell. On arrival, the Minotaur keeps searching nearby until the memory expires. The ML Minotaur replaces this with interception (FR-M-02) in Phase 4 |
| `patrol` | Nothing recent (FR-M-03) | Cycles between patrol points just outside each exit's safe zone |

In every mode the Minotaur never chooses a move into a wall or a safe zone (FR-G-05). It never stands still past the anti-camping limit (FR-G-09): once `idle_ticks` reaches `round(max_idle_seconds × tick_rate)`, it must move. It still reports a `predicted_exit`, the nearest-exit baseline defined in Appendix D, but does not use that prediction to hunt.

**Minotaur speed (FR-G-09, CR-11).** `minotaur.speed` is the number of moves the Minotaur gets per tick, with `0 < speed ≤ 1` and at most two decimal places. The game engine decides on which ticks the Minotaur moves, and the decision API does not change:

- The engine keeps a move credit, counted exactly in hundredths, which starts at `1 − speed`. Before each tick it adds `speed`. If the credit is then at least 1, the tick is a *move tick*: the decision's move is applied, and the credit drops by 1.
- Tick 1 is therefore always a move tick. Speed 1.0 moves on every tick, and speed 0.8 on 4 ticks in every 5.
- Every tick still has a decision (Appendix D). The decision is checked and logged the same way on every tick. On a tick that is not a move tick, its move is not applied and the Minotaur stays where it is.
- `idle_ticks` counts every consecutive tick on which the Minotaur did not move, move tick or not. The anti-camping limit above is unchanged. Below speed 1.0 the Minotaur may therefore overrun it by at most one tick, until its next move tick.

### 4.3 Training pipeline

| ID | Requirement |
|---|---|
| FR-M-06 | Four sim bots shall exist: exit-rusher and backtracker (**purposeful**, used for training), right-turner and random-walker (**aimless**, used only in gate and load test sets). Together the purposeful bots generate at least 300 headless games for the cold-start dataset |
| FR-M-07 | The trainer shall read step events of verified dataset runs from Elasticsearch for a configurable window (default 7 days), or simulate games in process under the committed `config/game.yaml` (`trainer simulate`); the model metadata records which. Train/test are split by game, never by row |
| FR-M-08 | Training settings — features, hyperparameters, data window — shall live in `model/config.yaml` in Git |
| FR-M-09 | Each trained model shall be saved with metadata: Git commit, Jenkins build number, data window, row count and metrics |
| FR-M-23 | Feature extraction shall live in one shared module imported by both `model/` and `minotaur/`, never reimplemented on the serving side |

FR-M-06 encodes a real trap: the label is "the active exit", which is only a valid target for a player who is actually heading somewhere. Training on the random-walker teaches the model to find signal that is not there. Excluding the aimless bots from training and keeping them in the gate set turns them into an adversarial test case instead of noise.

### 4.4 Gates

| ID | Gate | Pass condition |
|---|---|---|
| FR-M-10 | Quality gate | The candidate's exit-prediction accuracy at 50% of game time is ≥ the production model's on the same held-out games, **and** beats the "nearest exit" baseline (FR-M-18) |
| FR-M-11 | Fun gate | Over 50 simulated games against the sim bots, the candidate Minotaur's catch rate is between 40% and 60% |
| FR-M-12 | Latency gate | p95 decision time under load test is under 20 ms |

A model that fails any gate is not pushed to Docker Hub, and the build is marked failed with the reason and the measured number in the log.

**The two layers must not be conflated.** Promotion is decided on *prediction accuracy*, which is maximised. Difficulty is decided by *settings*, which are tuned to 50%. The fun gate checks the combination. Promoting on "closest to a 50% catch rate" would be satisfiable by a model that predicts at random, with Minotaur speed raised to compensate — so it could not distinguish a trained model from an untrained one, and would leave the domain-specific claim, the ablation test and drift monitoring all without foundation.

### 4.5 Versioning, deployment and retraining

| ID | Requirement |
|---|---|
| FR-M-13 | A model that passes all gates shall be baked into a `minotaur` image tagged `model-<build>` (an approved model promoted unchanged: its own `model_version`) and rolled out to Kubernetes |
| FR-M-14 | The model pipeline shall run on every push that changes `model/` or `features/`, and on a schedule at 02:00. A push under `model/approved/` promotes that approved model instead of training. The 02:00 schedule is suspended by the owner's decision of 2026-12-14 (see "Decisions recorded by the project owner") |
| FR-M-15 | The previous model image shall remain available for one-command rollback via `kubectl rollout undo` |
| FR-M-16 | Prediction accuracy shall be logged live, prediction against actual, so Kibana shows accuracy per model version. A drop of more than 10 points from the gate score writes an alert document to an Elasticsearch index surfaced on the Minotaur dashboard |
| FR-M-17 | Games shall be tagged `source: human` or `source: bot`, and bot games additionally tagged `bot_style`, so drift can be demonstrated and corrected by retraining |

### 4.6 Model evaluation and balance

A good model is one that clearly beats simple rules, not one with a high accuracy number.

| ID | Requirement | Pass condition |
|---|---|---|
| FR-M-18 | Baseline | The exit predictor beats "nearest exit" at 50% of game time, and beats the 33% uniform-random floor throughout. Both are scored offline as in Appendix B, "Offline scoring": only from what the Minotaur knew, never from the player's hidden position, and with a `null` prediction counted as incorrect, exactly as the live baseline is scored |
| FR-M-19 | Ablation | With identical settings, the ML Minotaur's catch rate against the purposeful bots is clearly higher than the rule-based Minotaur's |
| FR-M-20 | Settings sweep | A script runs 200 bot games for each of 2–3 combinations of Minotaur speed and sight range, and selects the combination minimising `abs(catch_rate − 50)` |
| FR-M-21 | **Removed** — per-level speed fallback | — |

Training rules that keep these numbers honest:

- **No leakage.** No input feature may contain the active exit, or the player's true position while they are hidden from the Minotaur.
- **Split by game.** Train and test sets never share steps from the same game.
- **Purposeful bots only.** Aimless bots are excluded from training (FR-M-06).
- **One feature module.** Serving and training compute features with the same code (FR-M-23).

Expected results: accuracy around 35% in the opening seconds, barely above the 33% random floor because nobody has committed to a direction yet, rising to 70–80% by mid-game. That rising curve is the project's headline chart.

If the model turns out *too* accurate and the catch rate exceeds 60%, the model is not weakened. The sweep lowers Minotaur speed or sight range instead. Capability belongs to the model; difficulty belongs to the settings.

## 5. System architecture

**Telemetry from the cluster becomes the next model image**
*One Minikube cluster, two tiers, and a closed MLOps loop*

```mermaid
flowchart LR
    subgraph cluster["Minikube cluster"]
        direction LR
        ingress["NGINX Ingress<br/>load balancer 1<br/>cookie affinity"] --> frontend["frontend<br/>nginx static page<br/>canvas renderer"]
        frontend --> game["game pods, 2<br/>rules, 10 Hz loop<br/>authoritative server"]
        game --> minotaur["minotaur, 2 to 10<br/>exit model + A*<br/>HPA 35% CPU, LB 2"]
    end

    cluster -- "JSON logs" --> filebeat["Filebeat<br/>DaemonSet"]
    filebeat --> logstash["Logstash<br/>parse, tag source"]
    logstash --> es["Elasticsearch<br/>30-day ILM"]
    es --> kibana["Kibana<br/>4 dashboards"]

    es -- "training data, 7-day window" --> jenkins
    github["GitHub<br/>push to main"] --> jenkins["Jenkins<br/>2 pipelines"]
    jenkins --> dockerhub["Docker Hub<br/>tagged by build"]
    dockerhub --> ansible["Ansible<br/>7 roles, deploy"]
    ansible -- "deploy" --> minotaur

    style minotaur stroke:#1a73e8,stroke-width:2px
```

*architecture · 2 load balancers, 1 autoscaled tier, 1 closed loop*

The game server and the Minotaur are separate services behind their own load balancers, so the CPU-heavy tier scales on its own. Delivery and logging tools sit outside the cluster.

- **Play path.** A player's WebSocket enters through the NGINX Ingress (load balancer 1) and stays on one game pod via cookie affinity. Every Minotaur decision goes through load balancer 2 to one of 2–10 model pods: ingress-nginx, balancing each request round robin over the minotaur Service's Ready pods (see the documentation corrections above).
- **Learning path.** Filebeat ships every pod's events to Logstash and Elasticsearch, where they serve as both monitoring data and the training corpus.
- **Delivery path.** A push to GitHub triggers Jenkins, which tests, pushes images to Docker Hub and deploys through Ansible. The model pipeline fetches its training data from Elasticsearch, so the loop closes: play generates telemetry, telemetry trains the next model, the next model is deployed into play.
- **Why two tiers.** Game pods mostly hold WebSocket connections and are I/O-bound. Minotaur pods run model inference plus A* pathfinding once per tick per game and are CPU-bound. Splitting them means expensive Minotaur capacity is added only when games need it — and it is the reason the HPA is a real demonstration rather than a staged one.

There is no Redis tier in v2, and no HPA on `game`: see Section 1's change table for why.

## 6. DevOps pipeline requirements

Two Jenkins pipelines deliver the system: an app pipeline on every push, and a model pipeline on model changes and on a schedule. Both are triggered by a GitHub webhook and deploy through Ansible to Kubernetes.

### 6.1 Version control

| ID | Requirement |
|---|---|
| FR-D-01 | All code, the level, configs, Dockerfiles, Compose files, Kubernetes manifests, Ansible playbooks and both Jenkinsfiles shall live in one GitHub repository |
| FR-D-02 | Work happens on feature branches merged into `main` by pull request; every team member commits regularly throughout the project |
| FR-D-03 | A GitHub webhook ("GitHub hook trigger for GITScm polling") shall start Jenkins within 10 seconds of a push to `main`, delivered through an ngrok HTTP tunnel whose static public URL forwards to Jenkins on `localhost:8080`. The webhook targets `https://<ngrok-dev-domain>/github-webhook/` (content type `application/json`, push events). ngrok runs as the systemd service `ngrok.service`, enabled at boot with `Restart=always`, so a reboot, a closed terminal or a crashed agent cannot silently break the trigger. The `jenkins` Ansible role verifies the service (Appendix C) |

FR-D-02 is graded directly — CR-01 asks for commit history by every member. One person merging everyone's work reads badly and is easy to avoid.

**Why ngrok.** v2 originally specified a smee.io channel. ngrok does the same job: it gives GitHub a fixed public URL for a Jenkins running on a laptop with no public IP. It is installed by the same Ansible role and meets the same 10-second trigger. ngrok is preferred for three reasons:

- It is a single binary that systemd can supervise directly, with no Node.js runtime for a relay client.
- It passes GitHub's request straight through to Jenkins. GitHub's *Recent Deliveries* page therefore shows Jenkins's real response, not a relay's automatic 200, which makes a broken trigger visible at once.
- Its local inspector (`localhost:4040`) can replay a delivery while debugging.

Neither tool is graded; CR-02 grades the webhook trigger itself. One real difference: smee kept Jenkins private, but the ngrok URL serves the whole Jenkins UI publicly, so anonymous access in Jenkins stays disabled.

### 6.2 App pipeline (`Jenkinsfile`, every push to `main`)

1. Checkout the commit from GitHub.
2. Secret scan with gitleaks. **The build fails on any finding** — this is the stage deliberately failed during the demo.
3. Build the game and frontend assets.
4. Unit tests with pytest: game rules, line of sight, noise, safe zones, end states, feature extraction. The build fails on any failure.
5. Level validation: every exit reachable from every valid start cell by at least two distinct simple routes that end at that exit and pass through no other exit (FR-G-02); braid ratio within 10–20%.
6. **Fun check, only when `config/game.yaml` changed** (FR-D-23): 30 bot games, build fails if catch rate leaves the 40–60% band.
7. Integration test: start the stack with Docker Compose, let the four sim bots each play a game to completion, then tear down.
8. Docker build of every changed service, tagged `<service>:<build>`, with `config/game.yaml` baked in (FR-D-24).
9. Image scan with Trivy. **Reports only, never blocks** — base-image CVEs appear through no fault of ours and must not turn the pipeline red during a demo.
10. Push images to Docker Hub using the token from the Jenkins credentials store.
11. Deploy: `ansible-playbook deploy.yml -e build=<build>`, which applies the manifests and waits for the rollout.
12. Smoke test: open the game page through the Ingress and check the version label equals `<build>`.
13. Notify the result: in the build log and an archived `notification.json`, and by Telegram when its credentials are configured.

**Runtime budget: under 5 minutes** for a push that changes one service. Thirteen stages run naively are easily 15 minutes on a laptop already hosting Minikube, Jenkins and ELK, which would make the demo impossible. To stay inside the budget: build only changed services using path filters, run gitleaks and the unit tests in parallel, cap the integration test at one bot and one game, and warm the Docker layer cache before the demo. Measure this at the Phase 1 gate, not in Phase 6 when the pipeline is too late to restructure.

### 6.3 Model pipeline (`Jenkinsfile.model`, pushes under `model/` or `features/`; the 02:00 run is suspended)

1. Fetch step events from Elasticsearch for the configured window, or simulate games under `config/game.yaml` (FR-M-07). A push under `model/approved/` skips training and evaluates the approved model (promote).
2. Train the exit predictor with the settings in `model/config.yaml`.
3. Run the quality gate, fun gate and latency gate (FR-M-10 to FR-M-12).
4. On pass, build and push `minotaur:model-<build>` (promote: the model's own version) to Docker Hub.
5. Deploy with the same Ansible role and log a `model_deployed` event to Elasticsearch, which Kibana draws as a deploy marker.

### 6.4 Containers

| ID | Requirement |
|---|---|
| FR-D-04 | Each service shall have its own Dockerfile using a slim base image, a non-root user and a health-check endpoint |
| FR-D-05 | `docker-compose.yml` shall start the full app stack — frontend, game, minotaur — for local development with one command |
| FR-D-06 | `docker-compose.elk.yml` shall start Elasticsearch, Logstash and Kibana with Elasticsearch heap capped at 1 GB and Logstash at 512 MB. Elasticsearch runs with xpack.security.enabled=true and xpack.security.http.ssl.enabled=false, so a real Elasticsearch credential exists for the vault to protect, over plain HTTP on localhost, with no certificate work |
| FR-D-24 | `config/game.yaml` shall be copied into the game image at build time, never mounted as a ConfigMap, so settings and build number are inseparable |

### 6.5 Configuration management (Ansible)

| ID | Requirement |
|---|---|
| FR-D-07 | Playbooks shall be organised as seven roles: `common`, `docker`, `k8s_cluster`, `secrets`, `elk`, `jenkins`, `deploy` |
| FR-D-08 | `site.yml` shall provision a fresh machine end to end; `deploy.yml` shall run only the deploy role |
| FR-D-09 | Ansible shall load secrets only from the encrypted `vault.yml`, never from plain variables |

### 6.6 Orchestration and scaling (Kubernetes)

| ID | Requirement |
|---|---|
| FR-D-10 | `game` and `minotaur` shall each run as a Deployment with at least 2 replicas, a ClusterIP Service, and CPU/memory requests and limits |
| FR-D-11 | The NGINX Ingress shall route players to `frontend` and `game`, with cookie-based session affinity and an extended read timeout for WebSockets |
| FR-D-12 | HPA on `minotaur`: 2–10 replicas at 35% average CPU |
| FR-D-13 | **Removed** — HPA on `game` |
| FR-D-14 | **Removed** — Redis StatefulSet |
| FR-D-15 | The trainer shall run as a container in the model pipeline on the Jenkins agent, like the other pipeline tools; Filebeat as a DaemonSet |

Resource requests on both Deployments are mandatory, not cosmetic: without them the HPA reports `<unknown>` targets and never scales.

### 6.7 Zero-downtime deployment (live patching)

| ID | Requirement |
|---|---|
| FR-D-16 | Deployments shall use a RollingUpdate strategy with `maxUnavailable: 0` and `maxSurge: 1` |
| FR-D-17 | Readiness probes shall keep traffic away from a pod until its model and config are loaded |
| FR-D-18 | `game` pods shall have a `preStop` hook that stops accepting new games, and `terminationGracePeriodSeconds: 60` so games in progress finish on the old version |
| FR-D-19 | **Removed** — Redis checkpointing and client reconnect |

### 6.8 Secrets (Ansible Vault)

| ID | Requirement |
|---|---|
| FR-D-20 | Ansible Vault shall store the Elasticsearch credentials, the Kibana encryption key and the notification token, encrypted with AES-256, in `ansible/group_vars/all/vault.yml` |
| FR-D-21 | Jenkins shall keep the vault password, Docker Hub token and notification token in its encrypted credentials store, and pass the vault password to `ansible-playbook` with `--vault-password-file` |
| FR-D-22 | The `secrets` role shall turn vault variables into Kubernetes Secrets, which pods read as environment variables. The vault password is never committed |

## 7. Non-functional requirements

The system must stay responsive at 40 concurrent games on a single 16 GB host, deploy without dropping a game, and keep every secret encrypted or out of the repository.

| ID | Category | Requirement | How it is verified |
|---|---|---|---|
| NFR-01 | Performance | Minotaur decision p95 under 20 ms at 40 concurrent games | Bot-runner load test; Kibana latency panel |
| NFR-02 | Performance | Game state broadcast at 10 ticks/s with jitter under 20 ms on the local network | Client-side tick timing log |
| NFR-03 | Scalability | A load of 40 sim-bot games triggers the HPA to add minotaur pods, and latency returns under target within 2 minutes | `kubectl get hpa -w` during load test |
| NFR-04 | Scalability | Requests spread across all minotaur pods within ±20% of the mean | Kibana requests-per-pod panel, over a sustained load run of at least 10 minutes (owner decision, 2026-12-14) |
| NFR-05 | Availability | Zero failed requests and zero games in progress dropped during an app or model rollout. A new game start refused by a draining pod (WebSocket close 1013, retryable) is reported separately | A curl loop plus 10 bot games running through a deploy |
| NFR-06 | Availability | Killing any one game or minotaur pod causes no visible outage | `kubectl delete pod` during play |
| NFR-07 | Security | No plaintext secret in Git, Jenkinsfiles, images or manifests | gitleaks in the pipeline; manual repo search |
| NFR-08 | Security | Containers run as non-root; Trivy findings are reviewed and recorded, not gating | Trivy report archived per build |
| NFR-09 | Security | The game API validates every input; the server rejects illegal or too-frequent moves | Unit tests with malformed inputs |
| NFR-10 | Maintainability | Services are independently buildable and deployable; Ansible uses roles | Repo structure review |
| NFR-11 | Reproducibility | Any deployed model traces to its commit, build, data window and metrics; any deployed game traces to its balance settings through its build number | Model metadata in the image and in Elasticsearch |
| NFR-12 | Resource use | The whole stack — cluster, ELK and Jenkins — runs on the 16 GB host inside the WSL VM (7.4 GiB, the WSL default), leaving headroom for a browser | `free -h` and `kubectl top` during the demo |

### 7.1 RAM budget

v1 specified a 14 GB ceiling without a breakdown, and the component defaults would have exceeded it before the HPA scaled anything. These are the numbers to configure.

| Component | Allocation | Note |
|---|---|---|
| Minikube | 6.0 GB | `--memory=6144 --cpus=4` |
| Elasticsearch | 1.5 GB | 1 GB heap plus overhead |
| Logstash | 0.8 GB | 512 MB heap |
| Kibana | 1.0 GB | |
| Jenkins | 1.5 GB | Stop idle agents between builds |
| Host OS and Docker daemon | 1.5 GB | |
| Headroom for a browser and terminals | 3.0 GB | |
| **Total** | **15.3 GB of 16 GB** | |

Measured on the demo machine (2026-12-14): the WSL VM has 7.4 GiB (no `.wslconfig`), and Minikube is capped at 6 GB. The 1,800-game load test ran inside it with ELK up and no Jenkins build running. Setting `memory=` in `.wslconfig` is optional.

If the machine starts swapping during the load test, the first lever is lowering the concurrent-game target, not raising Minikube. Reporting a load test at 30 games that actually works is worth more than claiming 200 and showing a frozen laptop.

## 8. Logging, monitoring and Kibana dashboards

Every service writes one JSON event per line to stdout. Filebeat ships them to Logstash, which enriches them and indexes them in Elasticsearch, where they feed four Kibana dashboards and the trainer.

### 8.1 Log pipeline

1. Services log structured JSON to stdout (schema in Appendix B). Pipeline events (`app_deployed`, `model_deployed`) are not written by any pod. The Jenkins deploy stage sends them as the same JSON to a Logstash `http` input bound to `127.0.0.1` on the host. Like the Beats input, it accepts no connections from outside the host, and they then pass through steps 3–5 like any other event.
2. Filebeat, as a DaemonSet, collects container logs and adds Kubernetes metadata: pod name, deployment, namespace, image tag.
3. Logstash parses the JSON, drops malformed lines, tags `source: human|bot` and `bot_style` on game events, and routes events to the indices `minotaur-game-*`, `minotaur-ai-*` and `minotaur-pipeline-*`.
4. Elasticsearch keeps 30 days of data under an index lifecycle policy.
5. Kibana dashboards are exported as saved objects into `elk/kibana/` in Git and imported by the `elk` Ansible role, so the dashboards are versioned too.

### 8.2 Dashboards

| Dashboard | Panels | Question it answers |
|---|---|---|
| Gameplay | Games per minute; win/loss ratio; escape time distribution; catch heatmap over the maze grid; which exit was active versus which was used | How are players doing, and where do they get caught? |
| Minotaur model | Exit-prediction accuracy over time, split by model version and by human/bot; prediction confidence against game time; catch rate per model version; drift alert status; fallback events | Is the current model good, and is it drifting? |
| Platform | Requests per pod; Minotaur p50/p95 latency; active games per game pod; pod count over time; errors by service | Is load balanced, is scaling working, is anything failing? |
| Delivery | Builds and deploys over time with outcome; gate results per model build; deploy markers overlaid on every time chart | What changed, and when? |

The catch heatmap is the single most persuasive gameplay panel: with one fixed maze and randomised starts, catch locations cluster around the corridors the Minotaur learns to intercept on, and that cluster visibly moves when a new model deploys.

### 8.3 Alerts

Three rules, evaluated in Kibana:

- Exit-prediction accuracy over the last 30 minutes drops more than 10 points below the deployed model's gate score.
- Minotaur p95 latency above 20 ms for 5 minutes.
- Error or fallback events above 1% of requests for 5 minutes.

**Licence constraint.** On the Elastic free and basic licence, the only alerting connectors available are the index connector and the server-log connector; Slack, webhook, email and PagerDuty all require a paid subscription. All rule types themselves are available on basic, so the rules are real — only the delivery channel is restricted. Each rule therefore writes its alert document to a `minotaur-alerts` index, which is surfaced as a panel on the Minotaur model dashboard. If an external ping is wanted for the demo, a ~20-line Python sidecar polls that index and posts to Telegram; this is optional and worth no marks.

## 9. Course requirement traceability matrix

Every requirement in the CSE 816 guidelines maps to at least one specified feature and one live demonstration. CR-01 to CR-12 secure the 20 working-project marks, CR-13 to CR-16 the 3 advanced-feature marks, CR-17 the 2 innovation marks and CR-18 the 5 domain marks.

| ID | Course requirement | Marks | How this project meets it | Spec refs | How it is demonstrated |
|---|---|---|---|---|---|
| CR-01 | Version control with Git and GitHub | 20 | One GitHub repo holds all code, the level, model config, Dockerfiles, Compose files, manifests, playbooks and both Jenkinsfiles; PR-based workflow | FR-D-01, FR-D-02 | Show the repo tree and commit history by every member |
| CR-02 | CI/CD with Jenkins, GitHub hook trigger for GITScm polling, Jenkins pipelines | 20 | Declarative `Jenkinsfile` (app) and `Jenkinsfile.model` (model); GitHub webhook via an ngrok tunnel | FR-D-03, 6.2, 6.3 | Push a commit; Jenkins starts within 10 s with no manual click |
| CR-03 | Containerisation with Docker and Docker Compose | 20 | Dockerfile per service; Compose for the local app stack, the pipeline integration test and ELK | FR-D-04 to FR-D-06 | `docker compose up` starts the game locally |
| CR-04 | Configuration management with Ansible playbooks | 20 | `site.yml` provisions the machine; `deploy.yml` deploys each build | FR-D-07, FR-D-08 | Pipeline deploy stage runs the playbook; show its output |
| CR-05 | Orchestration and scaling with Kubernetes | 20 | Deployments, Services, Ingress, DaemonSet, HPA, PodDisruptionBudgets | FR-D-10 to FR-D-15 | `kubectl get all` shows the running system |
| CR-06 | Monitoring and logging with the ELK Stack | 20 | Filebeat → Logstash → Elasticsearch → Kibana | Section 8 | Show events arriving live in Kibana Discover |
| CR-07 | Git updates trigger Jenkins fetching and building the code | 20 | Webhook starts the app pipeline; Checkout and Build stages | 6.2 steps 1–3 | Pipeline stage view after a push |
| CR-08 | Running automated tests | 20 | Unit tests, level validation, sim-bot integration games, the conditional config fun check; model gates in the model pipeline | 6.2 steps 4–7, FR-G-02, FR-M-10 to FR-M-12, FR-D-23 | Push a deliberately failing test; pipeline stops before Docker Hub |
| CR-09 | Pushing Docker images to Docker Hub | 20 | Images tagged `<service>:<build>`, pushed with the Docker Hub token from Jenkins credentials | 6.2 step 10 | Show the new tag on Docker Hub |
| CR-10 | Deploying the images to a target system | 20 | Ansible deploy role applies manifests to the Kubernetes cluster and waits for rollout | 6.2 step 11 | `kubectl rollout status` and new pod image tags |
| CR-11 | New changes visible on refreshing the application | 20 | Build and model version labels in the UI; the demo change is a **balance** change — Minotaur speed in `config/game.yaml` — which is visible in play, not just cosmetically | FR-G-14, FR-D-24, 6.2 step 12 | Push a measured speed change (Minotaur 0.7, player 0.71: catch rate 49.5 %, inside the fun band), refresh, see the new build number and a visibly slower Minotaur |
| CR-12 | Application logs feed ELK; Kibana dashboard visualises them with insights | 20 | Structured events from every service; four dashboards | Section 8, Appendix B | Walk through the Gameplay and Minotaur dashboards |
| CR-13 | Secure storage with Vault (Ansible Vault) | 3 | Ansible Vault encrypts app secrets in Git; the `secrets` role turns them into Kubernetes Secrets; Jenkins holds only the vault password and Docker Hub token. README justifies Ansible Vault under the guidelines' equivalent-tools clause | FR-D-09, FR-D-20 to FR-D-22 | `ansible-vault view group_vars/all/vault.yml`; gitleaks finds nothing in the repo |
| CR-14 | Modular design with Ansible roles | 3 | Seven roles, one per concern | FR-D-07 | Show `roles/` and the short `site.yml` |
| CR-15 | High availability and scalability with Kubernetes HPA | 3 | HPA on `minotaur` (2–10 at 35% CPU); two load balancers — the Ingress, and ingress-nginx balancing decisions per request over the minotaur Service's pods | FR-D-11, FR-D-12, NFR-03, NFR-04 | Load test with 40 sim-bot games; watch pods scale and load spread per pod in Kibana |
| CR-16 | Live patching without downtime (encouraged) | — | Rolling updates with readiness probes, `maxUnavailable: 0`, graceful drain of games in progress | FR-D-16 to FR-D-18, NFR-05 | Deploy a new Minotaur model while classmates are mid-game; no one is disconnected. Then `kubectl rollout undo` |
| CR-17 | Innovation | 2 | The fun gate, which blocks a model that makes the game unwinnable even when its accuracy improved; ELK telemetry reused directly as the training corpus; deploy markers per model version on every chart; automatic fallback to rule-based hunting when the model service fails | FR-M-11, FR-D-23, FR-M-22, 8.2 | Show a model build blocked by the fun gate with its measured catch rate |
| CR-18 | Domain-specific project (MLOps) | 5 | Full closed loop: telemetry → training → quality, fun and latency gates → versioned model image with full metadata → rolling deploy → live accuracy and drift monitoring → scheduled retraining | Section 4 | Show accuracy falling when a new bot style arrives, then a retrained model recovering |

DevSecOps stages — gitleaks blocking, Trivy reporting, non-root containers — are extra. They strengthen CR-13 and CR-17 without being claimed as the domain.

**On one model being enough for CR-18.** The 5 marks are for targeting the MLOps domain, which is demonstrated by automated training, gating, versioning, deployment and drift monitoring. A second model adds nothing to that list and roughly doubles the ML work, which is why the move predictor is a flagged stretch rather than a requirement.

## 10. Testing strategy, acceptance criteria and demo script

The project is accepted when every row of Section 9 can be shown live in one run of about 10 minutes, with all automated tests and gates passing.

### 10.1 Test levels

| Level | Tool | What it covers | Runs in |
|---|---|---|---|
| Unit | pytest | Movement, line of sight, noise, safe zones, end states, feature extraction, interception geometry | App pipeline |
| Level validation | pytest | Every exit reachable from every valid start cell by at least two distinct simple routes that end at that exit and pass through no other exit (FR-G-02); braid ratio within 10–20% | App pipeline |
| Config fun check | Python | 30 bot games when `config/game.yaml` changes; catch rate must stay in band | App pipeline, conditional |
| Integration | Docker Compose + sim bots | Four bots each finish a game against the real services | App pipeline |
| Model gates | Python | Quality gate with baseline, fun gate, latency gate; plus the ablation and the settings sweep run manually | Model pipeline |
| Smoke | curl | Page loads through the Ingress and shows the new build number | After every deploy |
| Load | Bot runner | 40 concurrent games; HPA scaling and latency | Manually before the demo |
| Resilience | kubectl | Pod deletion and rollout during play; minotaur service killed to exercise the FR-M-22 fallback | Manually before the demo |

### 10.2 Acceptance criteria

- A push to `main` deploys a visible change with no manual step, and the pipeline completes in under 5 minutes.
- A failing test stops the pipeline before Docker Hub.
- Kibana shows live gameplay, model, platform and delivery dashboards.
- The load test scales minotaur to at least 6 pods, with p95 latency back under 20 ms.
- A rollout during play drops zero games.
- `kubectl rollout undo` restores the previous model in one command.
- No plaintext secret is found in the repository.
- A model build has been blocked by a gate at least once, with the reason and the measured number visible.
- The exit predictor beats the "nearest exit" baseline, and the ML Minotaur out-catches the rule-based one at identical settings.
- A retrained model is deployed and its version appears in the UI and in Kibana.

### 10.3 Demo script (about 10 minutes)

1. Show the repo, the seven Ansible roles, the short `site.yml`, and `ansible-vault view` on the encrypted secrets file.
2. Classmates join and play while the Gameplay dashboard fills.
3. Push a **balance** change — Minotaur speed in `config/game.yaml`. Walk through the Jenkins stages, including the conditional fun check. Refresh: new build number, and the Minotaur visibly changes speed in play. The measured change is 0.7/0.71 (a slower Minotaur, catch rate 49.5 %); the player must stay faster than the Minotaur (FR-G-06).
4. Push a deliberately broken test; show the pipeline stopping before Docker Hub.
5. Push a `config/game.yaml` value that breaks balance; show the fun check rejecting it in about two minutes, without a training run.
6. Start the 40-game load test; show the HPA adding minotaur pods and requests spreading evenly across pods in Kibana.
7. Trigger the model pipeline; show the three gates, then the new Minotaur rolling out while classmates are still mid-game, with nobody disconnected.
8. Run `kubectl rollout undo` to put the previous model back in one command.
9. Show exit-prediction accuracy by model version, and the bot-style drift story: accuracy falling when a new style arrives, then recovering after retraining. Show the ablation beside it — the ML Minotaur's catch rate against the rule-based one at identical settings — since that is the evidence the model does anything at all.
10. Show a past model build rejected by the fun gate, with its measured catch rate.

Steps 4, 5 and 8 are each under two minutes and need no training run, so they are the resilient core of the demo. If time runs short, cut step 2 and shorten step 6.

## 11. Appendices

### Appendix A — Repository structure

```text
minotaur-maze/
├── frontend/              # canvas game page, served by nginx
│   └── maze-viewer/       # read-only level viewer (development aid, not deployed)
├── mazecore/              # shared package: maze, rules primitives, rule-based Minotaur (see below)
│   └── test/
├── game/                  # FastAPI game server: rules, loop, WebSocket, FR-M-22 fallback
│   └── test/
├── minotaur/              # FastAPI decision service (Appendix D): rule-based now, model from Phase 4
│   └── test/
├── features/              # shared feature extraction, imported by model/ and minotaur/ (FR-M-23)
├── model/                 # trainer, gates, config.yaml
├── simbots/               # 4 scripted player bots, bot runner, load test; play over Appendix E
├── levels/                # the one level file
├── config/game.yaml       # tick rate, ranges, timings, Minotaur speed
├── k8s/                   # Deployments, Services, Ingress, HPA, Job, DaemonSet
├── ansible/
│   ├── site.yml
│   ├── deploy.yml
│   └── roles/{common,docker,k8s_cluster,secrets,elk,jenkins,deploy}/
├── elk/                   # Logstash pipeline, Filebeat config, Kibana saved objects
├── docs/SRS.md            # this document, in the repo
├── docker-compose.yml
├── docker-compose.elk.yml
├── Jenkinsfile
└── Jenkinsfile.model
```

`features/` is new in v2. It exists so that train-time and serve-time features cannot drift apart.

`mazecore/` was added at the start of Phase 2, for the same reason. It is a plain Python package that `game/`, `minotaur/` and `simbots/` each depend on through a path dependency, and it is copied into each of their images. It holds:

- the level: loading and validating `levels/maze.json` with the `level` settings, and the graph algorithms behind them;
- the rule settings from `config/game.yaml`;
- movement legality, line of sight and hearing;
- the rule-based Minotaur policy: the FR-M-19 ablation baseline and the FR-M-22 fallback;
- the Appendix B event envelope and build information.

The game server keeps what only it may do: the authoritative tick engine, the game loop and the WebSocket endpoint. `features/` stays separate, because only `model/` and `minotaur/` use it. Both the game and minotaur images bake in `levels/` and `config/game.yaml` (FR-D-24), so a build's two services agree on the maze and its settings. When a rollout pairs builds that do not, the `config_hash` check (Appendix D) detects it.

### Appendix B — Log event schema

Common fields come in two groups:

- **Every event** carries `ts`, `event`, `service`, `build` and `model_version`.
- **Game events** — every event that belongs to one game: `game_start`, `step`, `minotaur_decision`, `prediction_outcome`, `fallback`, `game_end`, and an `error` raised inside a game — also carry `game_id`, `source` (`human` or `bot`) and, for bot games, `bot_style` (`exit_rusher`, `backtracker`, `right_turner` or `random_walker`; `null` for human games).

Events outside a game (`http_request`, `model_trained`, `model_deployed` / `app_deployed`, and an `error` outside a game) leave out `game_id`, `source` and `bot_style`; Logstash applies its `source` and `bot_style` checks to game events only. Pod, deployment, namespace and image identity come from the Kubernetes metadata Filebeat adds (Section 8.1 step 2), not from fields in the event.

Conventions: a cell is `[x, y]`, as in `levels/README.md`. An exit is identified by its id (`0`, `1` or `2`). A direction is `up`, `right`, `down` or `left`. Ticks are numbered from 1: tick *n* is the *n*-th step of the game.

Event-specific fields:

| Event | Service | Extra fields |
|---|---|---|
| `game_start` | game | `active_exit`, `start_cell`, `player_nick`, `minotaur_start`, `minotaur_seen` |
| `step` | game | `tick`, `x`, `y`, `move`, `dist_to_exits`, `running`, `minotaur_seen`, `minotaur_x`, `minotaur_y`, `minotaur_heard` |
| `minotaur_decision` | minotaur | `mode` (chase, hunt, patrol), `predicted_exit`, `exit_confidence`, `intercept_cell`, `latency_ms`, `pod` |
| `prediction_outcome` | game | `predicted_exit`, `actual_exit`, `correct`, `game_time_pct`, `from_fallback` |
| `fallback` | game | `reason` (error, deadline, illegal_move or config_mismatch), `latency_ms` |
| `game_end` | game | `result` (escaped, caught, timeout, abandoned), `duration_s`, `exit_used`, `catch_x`, `catch_y` |
| `model_trained` | trainer | `metrics`, `rows`, `data_window`, `gates` (pass or fail per gate, with measured values) |
| `model_deployed` / `app_deployed` | pipeline | `image`, `commit`, `build` |
| `pipeline_run` | pipeline | `job`, `result`, `duration_s`, `commit` |
| `error` | any | `message`, `stack` |
| `http_request` | game, minotaur | `method`, `path`, `status`, `latency_ms`. Not written for health-check probes (`/health`) |

Note that `prediction_outcome` carries `game_time_pct`. The quality gate (FR-M-10) is evaluated at 50% of game time, and accuracy is meaningless without knowing how far into a game a prediction was made — early predictions are near-random by design.

**Field definitions.** These are the precise meanings of fields whose names alone are ambiguous:

| Event | Field | Definition |
|---|---|---|
| Game events written by `game` | `model_version` | The game server's current model label (Appendix E, "Version labels"). `prediction_outcome` is the exception, below |
| `game_start` | `start_cell` | The player's start cell (FR-G-17) |
| `game_start` | `player_nick` | The nickname from the `start` message (Appendix E). Bots send their style as the nickname. `bot_style` remains the field that identifies a bot game |
| `game_start` | `minotaur_start` | The Minotaur's start cell (FR-G-20) |
| `game_start` | `minotaur_seen` | Whether the player and the Minotaur were in line of sight at game start: the `sighting` for the tick-1 decision |
| `step` | — | One event per applied tick per game, written after the tick is applied, including the tick that ends the game. The tick at which a game is abandoned is not applied (FR-G-19) and has no `step` |
| `step` | `x`, `y` | The player's cell after the tick |
| `step` | `move` | The direction applied this tick, or `null` if the player did not try to move. Running is recorded in `running` |
| `step` | `dist_to_exits` | List of three integers, indexed by exit id: the shortest walkable path from the player's cell after the tick to each exit |
| `step` | `running` | Whether the player ran this tick |
| `step` | `minotaur_seen` | Whether the player and the Minotaur were in line of sight at the end of the tick (FR-G-08). The same value decides whether the player is shown the Minotaur |
| `step` | `minotaur_x`, `minotaur_y` | The Minotaur's cell after the tick |
| `step` | `minotaur_heard` | Whether the Minotaur heard the player run this tick (FR-G-07). The noise cell is the player's cell after the tick, `x`, `y` |
| `game_start`, `step` | Minotaur fields | Logged for the offline replay only. They go to Elasticsearch, and never into a decision request (beyond `sighting` and `noise`) or a client message (beyond Appendix E) |
| `minotaur_decision` | — | One event per decision the minotaur service returns. Fallback decisions are made in the game server and recorded as `fallback` events instead |
| `minotaur_decision` | `predicted_exit`, `exit_confidence`, `intercept_cell` | As in the Appendix D response. The rule-based Minotaur logs the nearest-exit baseline as `predicted_exit`, and `null` for the other two |
| `minotaur_decision` | `latency_ms` | Time spent inside the service on this decision, from receiving the request to sending the response |
| `minotaur_decision` | `pod` | The pod's hostname. It is carried in the event itself because per-pod decision latency is a Platform dashboard panel |
| `fallback` | `reason` | `error`: the request failed or the service answered with a non-2xx status (other than 409) or an invalid body. `deadline`: there was no answer within 50 ms. `illegal_move`: the answer's move breaks the game rules (FR-M-22). `config_mismatch`: the service answered 409 because its `config_hash` differs (Appendix D) |
| `fallback` | `latency_ms` | Time the game server waited before giving up on the service |
| `prediction_outcome` | `model_version` | The `model_version` of the decision evaluated at this checkpoint (step 4 below), not the game server's label. A fallback decision is `rule-based` |
| `prediction_outcome` | `from_fallback` | `true` if that decision was made by the game server's fallback (FR-M-22) rather than returned by the minotaur service |
| `game_end` | `duration_s` | Number of ticks applied, which is also the number of `step` events, divided by `tick_rate`. A game abandoned before tick 1 has `duration_s` 0 |
| `game_end` | `exit_used` | The exit id the player escaped through, which is always the active exit. `null` unless `result` is `escaped` |
| `game_end` | `catch_x`, `catch_y` | The catch cell. `null` unless `result` is `caught` |
| `app_deployed` | — | One event per deployed image, so each service's rollout is a separate marker. `image` is the full reference `<namespace>/<service>:<build>`. `commit` is the full Git commit. `build` is the common field |
| `pipeline_run` | — | One event per run of the app pipeline, passed or not, written in its `post { always }` step. `job` is the Jenkins job name, `result` the run's result so far (SUCCESS, UNSTABLE, FAILURE or ABORTED), `duration_s` its wall time to that point, `commit` the full Git commit or `unknown` if checkout failed. Best effort: if Logstash is down, the run's result is unchanged and no event is written |

**`prediction_outcome` cadence.** This is the only rule for when the event is written:

1. It is written when a game ends, for every result, provided the game lasted at least one tick (`T ≥ 1`, where `T` is the number of ticks applied).
2. Every such game gets **exactly ten** events, one for each `game_time_pct` in 10, 20, … 100.
3. Checkpoint `p` is tick `t_p = ceil(p × T / 100)`. Short games reuse ticks, so if `T = 4`, checkpoints 10 and 20 are both tick 1.
4. The decision evaluated is the one for tick `t_p`, whether it came from the minotaur service or from the fallback. Every applied tick has exactly one decision used by the game. `predicted_exit` is that decision's `predicted_exit`, which may be `null`.
5. `actual_exit` is the game's active exit.
6. `correct` is `predicted_exit == actual_exit`, and is `false` when `predicted_exit` is `null`. A Minotaur that cannot predict scores zero, never a free guess.

Accuracy at `p` % of game time is the share of `correct: true` events with that `game_time_pct`. To compare model versions (FR-M-16), group by `model_version` with `from_fallback: false`, so fallback decisions never count towards a model. To exclude abandoned games, group by game result.

**Offline scoring (FR-M-10, FR-M-18).** The quality gate and the baseline requirement are evaluated offline, by replaying held-out games from their `game_start` and `step` events. They never read live `prediction_outcome` events; a candidate model has none. The replay uses the same checkpoints and scoring as above (steps 3, 5 and 6), and only what the Minotaur knew:

1. The Minotaur's observations are rebuilt from the events. `game_start.minotaur_seen` is a sighting of `start_cell` at game start. For each tick *t*, `step.minotaur_seen` is a sighting, and `step.minotaur_heard` a noise, at that step's `x`, `y`, at the end of tick *t*. The Minotaur's own cells are `minotaur_start` and `minotaur_x`, `minotaur_y`.
2. At checkpoint `p`, a predictor is given the observations up to the end of tick `t_p − 1` (up to game start when `t_p = 1`). That is exactly what the live decision for tick `t_p` had. Models compute their features from these with the shared feature module (FR-M-23).
3. The nearest-exit baseline applies the Appendix D rule to the same observations: the exit with the shortest walkable path from the most recently observed cell, with ties going to the lowest id. It is `null` (incorrect) before any observation.

The player's true position on ticks the Minotaur did not observe, and `dist_to_exits`, are never inputs to a prediction. They remain available for labels and analysis.

**When each event type first appears.** The Phase 2 exit gate ("every event type in Appendix B arrives in Elasticsearch") covers the event types produced in Phase 2. `model_trained` and `model_deployed` are produced only by the model pipeline. They are verified at the Phase 4 gate, never simulated before it exists.

| Event | Produced by | First produced | Verified at |
|---|---|---|---|
| `http_request`, `error` | game, minotaur | Phase 1 (game), Phase 2 (minotaur) | Phase 2 gate |
| `game_start`, `step`, `game_end` | game | Phase 2 | Phase 2 gate |
| `minotaur_decision` | minotaur | Phase 2 | Phase 2 gate |
| `fallback` | game | Phase 2 (FR-M-22 fallback) | Phase 2 gate |
| `prediction_outcome` | game | Phase 2, nearest-exit baseline (FR-M-18) | Phase 2 gate |
| `app_deployed` | pipeline (deploy stage) | Phase 2 | Phase 2 gate |
| `pipeline_run` | pipeline (`post` step) | Phase 3 | First Jenkins run of the Phase 3 `Jenkinsfile` |
| `model_trained` | trainer (model pipeline) | Phase 4 | **Phase 4 gate** |
| `model_deployed` | model pipeline | Phase 4 | **Phase 4 gate** |

### Appendix C — ngrok service

The unit running on the demo machine, installed by hand in Phase 0. The `jenkins` Ansible role checks that it is enabled and active (FR-D-03). The role can also install a hardened variant (an unprivileged `ngrok` user, the token in `/etc/ngrok/ngrok.env`), opt-in through `jenkins_manage_ngrok`; that needs the ngrok token in the vault.

```ini
# /etc/systemd/system/ngrok.service
[Unit]
Description=Ngrok tunnel for Jenkins
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=suryans
ExecStart=/usr/local/bin/ngrok http 8080 --config=/home/suryans/.config/ngrok/ngrok.yml
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

- `ngrok http 8080` forwards to Jenkins on `localhost:8080`. With no `--url` flag, ngrok serves the account's static dev domain, so the webhook URL never changes.
- The auth token is in the user's `ngrok.yml`, outside the repository.
- `Restart=always` with `RestartSec=5` brings the agent back after a crash or an exit.
- Logs go to the journal: `journalctl -u ngrok`.

### Appendix D — Minotaur decision API (FR-M-24)

The game server asks the minotaur service for one decision per tick per game: `POST /decide`, through load balancer 2 (ingress-nginx, per request, to the minotaur Service's pods). That includes ticks on which the Minotaur is not scheduled to move (Section 4.2, "Minotaur speed"); on those, the decision is checked and logged, but its move is not applied. The API is **stateless**. Everything a decision needs is in the request, so any pod can answer any decision and the HPA can add pods mid-game (FR-D-12, NFR-04). Changing this contract follows the Build Plan rule for shared contracts: Dev A and Dev C together, with this appendix updated in the same PR.

**Request.** A JSON object. Every field is required, and the service rejects a request with a missing field, a wrongly typed field, or **any field not listed here** (HTTP 422). That is how FR-G-04 is enforced.

| Field | Type | Meaning |
|---|---|---|
| `game_id` | string, 1–64 chars | For logging only |
| `source` | `"human"` or `"bot"` | For logging only |
| `bot_style` | bot style (Appendix B) or `null` | For logging only. `null` exactly when `source` is `human` |
| `config_hash` | string, 16 lowercase hex characters | The game server's gameplay configuration fingerprint (see "Configuration check" below). Checked by the service, never used in a decision |
| `tick` | integer ≥ 1 | The tick this decision is for |
| `minotaur` | cell | The Minotaur's current cell. It must be walkable and outside every safe zone |
| `idle_ticks` | integer ≥ 0 | How many consecutive ticks the Minotaur has not moved |
| `sighting` | cell or `null` | The player's cell if the Minotaur and the player were in line of sight at the end of the previous tick (at game start, for tick 1). Otherwise `null` |
| `noise` | cell or `null` | The player's cell at the end of the previous tick, if the player ran during that tick and the Minotaur heard it (FR-G-07). Otherwise `null`. Always `null` for tick 1 |
| `memory` | object or `null` | The `memory` from this game's previous decision, passed back unchanged. `null` for tick 1 |

What the request deliberately leaves out: the active exit (FR-G-04), and the player's position whenever it is not in `sighting` or `noise`. The game server computes `sighting` and `noise` with the same `mazecore` perception code that the game rules use, so the Minotaur perceives exactly what the rules say it can, and nothing more. The three logging-only fields label the `minotaur_decision` event (Appendix B) and must never influence a decision. The same request with different logging fields gets the same decision.

**Response.** HTTP 200 with a JSON object:

| Field | Type | Meaning |
|---|---|---|
| `move` | direction or `null` | The Minotaur's move this tick. `null` means stand still |
| `mode` | `"chase"`, `"hunt"` or `"patrol"` | Section 4.2 |
| `predicted_exit` | exit id or `null` | The exit the Minotaur believes the player is heading for |
| `exit_confidence` | number in [0, 1] or `null` | The model's probability for `predicted_exit`. `null` for the rule-based Minotaur |
| `intercept_cell` | cell or `null` | The interception target (FR-M-02). `null` for the rule-based Minotaur |
| `model_version` | string | What produced the decision (FR-M-05). `rule-based` for the rule-based Minotaur; `model-<build>` from Phase 4 |
| `memory` | object, at most 4 KB as JSON | Opaque state for the next decision of this game |

**The rule-based `predicted_exit`** is the "nearest exit" baseline (FR-M-18), computed only from what the Minotaur knows. The player's last known cell is the most recent `sighting` or `noise` cell of this game, however old. The prediction is the exit with the shortest walkable path from that cell, with ties going to the lowest exit id. It is `null` if the Minotaur has never seen or heard the player.

**Memory.** The service owns the format. The game server stores each game's latest `memory` and sends it back on the next decision. It never reads it, edits it, or uses it for anything else. Because the fallback (FR-M-22) runs the same `mazecore` policy, a fallback decision reads and returns memory in the same format, and the hunt continues seamlessly across fallbacks. The memory carries a format version. A policy given a memory it does not recognise, for example during a rollout from another version, starts afresh as it would on tick 1, rather than failing.

**Configuration check.** Both images bake in `config/game.yaml` and `levels/maze.json` (FR-D-24). During a rollout, a game pod of one build can call a minotaur pod of another.

- **The fingerprint.** `config_hash` is the first 16 hexadecimal characters of the SHA-256 of the canonical JSON (keys sorted, no whitespace) of `{"config": <parsed config/game.yaml>, "level": <parsed levels/maze.json>}`. `mazecore` computes it once at startup, so comments and formatting do not change it.
- **Mismatch.** The service compares the request's `config_hash` with its own. If they differ, it answers HTTP 409 and makes no decision, and the game server falls back with `reason: config_mismatch`.
- **Effect.** A rollout that changes neither file never mismatches. One that does mismatches only while old and new pods overlap, and every such decision is made by the fallback with the game server's own configuration.
- **Scope.** There is no other version negotiation.

**Failures.** The game server enforces all of these. The service is never trusted:

| What happens | Game server's response |
|---|---|
| No complete response within 50 ms of sending the request | Fallback decision, `fallback` event with `reason: deadline` |
| HTTP 409: the service's `config_hash` differs | Fallback decision, `reason: config_mismatch` |
| Connection error, any other non-2xx status, invalid JSON, a response that breaks the schema above, or a `memory` over 4 KB | Fallback decision, `reason: error` |
| A `move` the rules reject: into a wall or a safe zone, or standing still past the anti-camping limit | Fallback decision, `reason: illegal_move` |

**Last resort.** If the fallback itself fails, the game server logs an `error` event and moves the Minotaur to the first cell it may legally enter, trying up, right, down and left in that order. "Fails" means the fallback raises an error, or returns a move the rules reject.

- This decision has `predicted_exit: null` and counts as a fallback decision.
- A legal move always exists. The Minotaur stands either on a cell it entered by a legal move, and can step back, or on a start cell with a neighbour it may enter (FR-G-20).
- If none is found all the same, the game ends as `abandoned`, and the server closes the connection with 1011.
- The game server never applies an illegal move, and its tick loop never crashes on a decision.

**Health.** `GET /health` returns `{"status": "ok", "service": "minotaur", "build": "<build>", "model_version": "<version>", "config_hash": "<hash>"}`. It is not logged as an `http_request` (Appendix B).

Example, a decision for tick 42 while the player is in sight:

```json
{"game_id": "9f1c2a7e", "source": "bot", "bot_style": "exit_rusher",
 "config_hash": "3b9e0c1d52a7f468", "tick": 42,
 "minotaur": [15, 9], "idle_ticks": 0, "sighting": [15, 13], "noise": null,
 "memory": {"v": 1, "patrol_index": 2, "last_known": [15, 11], "last_known_tick": 39}}
```

```json
{"move": "down", "mode": "chase", "predicted_exit": 0, "exit_confidence": null,
 "intercept_cell": null, "model_version": "rule-based",
 "memory": {"v": 1, "patrol_index": 2, "last_known": [15, 13], "last_known_tick": 42}}
```

The memory shown is only an illustration of an opaque object. Its contents are not part of this contract.

### Appendix E — Game WebSocket protocol (FR-G-12)

Browsers and sim bots play through the same protocol. Bots have no special messages; the only difference is `bot_style` in `start`. The endpoint is `/ws` on the game service: through the Ingress on the cluster, and through the frontend's nginx under Docker Compose.

- Every frame is a text frame holding one JSON object with a `type` field.
- One connection plays one game. After the game ends, the server closes the connection, and a new game opens a new connection.
- The server is authoritative (Section 2.4). The client sends only the keys the player is holding, and never positions or outcomes.

**Client → server.**

| `type` | Fields | Rules |
|---|---|---|
| `start` | `nickname`: 1–20 characters of letters, digits, space, `_` or `-`, with surrounding spaces trimmed. `bot_style`: a bot style (Appendix B), or `null` or absent for a human | Must be the first message, and is sent exactly once. A human game has `source: human`, a game with a `bot_style` has `source: bot` (FR-M-17) |
| `input` | `direction`: a direction or `null`. `running`: boolean (Shift) | The keys the player is holding now. The input is kept until the next `input` and is applied from the next tick |

**Applying input at a tick.** The server applies the held `direction` and `running` once per tick (FR-G-06). A tap is a direction that was received since the previous tick but has already been released. It is applied once, at that tick, with the `running` value it was sent with, so a key press shorter than a tick is never lost. Further messages within a tick only update the held state. The player moves at most once per tick.

**Protocol violations** (NFR-09) are:

- a frame over 1 KB, or invalid JSON;
- an unknown `type`, or a missing, extra or invalid field;
- `input` before `start`, or a second `start`;
- flooding: more than 100 messages in any one-second window.

The server answers a violation with an `error` message and closes the connection with code 1008. A game in progress then ends as `abandoned` (FR-G-19).

**Input rate.** Up to 20 messages in any one-second window are handled as described above. Beyond that, further `input` messages in the window are coalesced. Each one still replaces the held state, so the latest keys always count, but none of them registers a tap. Fast key tapping therefore never ends a game. Only flooding does.

**Server → client.**

| `type` | When | Fields |
|---|---|---|
| `welcome` | Once, after a valid `start` and before tick 1 | `game_id`; `build` (the game server's build number); `model_version`; `tick_rate`; `max_ticks` (FR-G-18); `maze` (`width`, `height`, `grid` exactly as in `levels/maze.json`); `exits` (`[{"id", "cell"}]`); `active_exit`; `safe_zones` (a list indexed by exit id, each a list of cells); `player` (the start cell); `minotaur` (its cell if in line of sight, otherwise `null`) |
| `state` | Once per tick, after the tick is applied: 10 per second (FR-G-12) | `tick`; `elapsed_s` (`tick / tick_rate`); `player`; `running`; `minotaur` (its cell if the two are in line of sight at the end of the tick, otherwise `null`: the same value as the `step` event's `minotaur_seen`) |
| `end` | Once, after the final `state` | `result` (as `game_end`); `tick`; `duration_s`; `exit_used`; `catch_cell` (`null` unless caught); `minotaur` (its cell after an escape, otherwise `null`). Then the server closes with code 1000 |
| `error` | On a protocol violation or a server fault | `message`. Then the server closes with code 1008 (violation) or 1011 (server fault) |

**Shutdown (FR-D-18).** When the game server is told to stop, it stops accepting new games. A `start` it receives from then on is refused: the server sends an `error` and closes with code 1013 (try again later), and no game is created. Games already in progress continue to their normal end and close with 1000 as usual. Only a game still in progress when the process must exit ends as `abandoned` (FR-G-19), and the server closes it with code 1001. With `game.max_duration_seconds` inside the grace period (FR-G-18), that happens only if the pod is killed early.

**Never sent to a client:** the Minotaur's position while it is out of line of sight (FR-G-13), its `mode`, its `memory`, and its predictions. The client draws exactly what the player is entitled to see. A cheating client or a bot learns nothing more by reading the messages.

**Version labels (FR-G-14).**

- **Build label.** The frontend page carries its build number in the HTML, in the element `id="build"`, baked into the frontend image. `welcome.build` is the game server's build. One deploy ships both at the same build number, so the two must match.
- **Model label.** `welcome.model_version` is the model version the game server last received from the minotaur service, from `/health` at startup and then from each decision. If the service has not answered since the game server started, every decision comes from the rule-based fallback, and the label is `rule-based`.

**HTTP companion.** `GET /api/info` on the game service returns `{"service": "game", "build": "<build>", "commit": "<commit>", "model_version": "<version>"}`. It lets the post-deploy smoke test (Section 6.2 step 12) check that the game server, and not only the page, runs the new build. Every request to it is logged as an `http_request`.
