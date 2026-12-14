# SRS reconciliation

## Status (2026-12-14)

`docs/SRS.md` was edited once, for **documentation corrections only**: its
section "Documentation corrections, Phases 4–6 (2026-12-14)" lists each
one. They describe behaviour that is implemented, committed and verified,
and none changes what a requirement asks for. Every other item stays a
proposal: it would change a requirement's meaning, so it needs the team's
decision. The project owner decided R12 and R15 on 2026-12-14 (recorded
in `SRS.md`, "Decisions recorded by the project owner"). The items still
marked DECISION NEEDED are open: no answer has been assumed for them.

| # | Status | Notes |
|---|---|---|
| R1 FR-G-03 active exit | **DECISION NEEDED** | Implemented as "furthest from the start". The start cell is random over 12 cells shared 4/4/4 between the exits, so the active exit still varies from game to game, but it is not "chosen at random" as written |
| R2 FR-G-06 speeds | **PARTLY APPLIED** | The committed speeds (0.81/0.8) are now in SRS 3.2 as committed values. The new invariant "the player is always faster" (enforced by the loader) changes a requirement: decision needed |
| R3 FR-G-17 start cells | **NO CHANGE NEEDED** | 12 start cells, all at least 20 cells from every exit, chosen at random: this satisfies FR-G-17 as written. The 4/4/4 balance is an addition, not a contradiction |
| R4 FR-G-20 Minotaur start | **DECISION NEEDED** | Implemented within `start_radius` 6 of the centre, a narrower set than the SRS's "walkable cells outside every safe zone" |
| R5 FR-M-03 patrol | **DECISION NEEDED** | The ML Minotaur waits on the predicted path; the rule-based one patrols |
| R6 Appendix E `end.minotaur` | **APPLIED** | Documentation correction |
| R7 FR-M-07 training data | **DECISION NEEDED** | `model-p4c-r2` was trained on simulated games. Tied to R12 |
| R8 FR-M-18 | **NO CHANGE NEEDED** | 10/10 checkpoints |
| R9 SRS 3.2 values | **APPLIED** | Committed-value column added; starting values kept |
| R10 FR-M-13 / FR-G-14 tag | **APPLIED; owner confirmation open** | Extends the requirement text. See [FR-M-13 and FR-M-14](#fr-m-13-and-fr-m-14-exact-wording) |
| R11 FR-M-14 trigger paths | **APPLIED; owner confirmation open** | Extends the requirement text. See [FR-M-13 and FR-M-14](#fr-m-13-and-fr-m-14-exact-wording) |
| R12 nightly 02:00 | **DECIDED (owner, 2026-12-14): stays suspended** | The production model stays `model-p4c-r2`; automatic replacement by a nightly model is not authorised. The cron line is commented out (`621d84d`). FR-M-14's 02:00 run is therefore **not met, by decision**. It failed every night at Train because `model/config.yaml` (frozen) lists only Phase 3 datasets. Re-enabling it would need Phase 4c datasets and a new decision |
| R13 FR-D-15 trainer as a Job | **DECISION NEEDED** | The trainer runs as a container in the model pipeline. There is no Kubernetes Job in the cluster, and CR-05 lists "Job" among the objects that cover it |
| R14 NFR-05 wording | **DECISION NEEDED** (low risk) | The live tests refused no game start (A6: 0 refused, 0 dropped), but a start sent to a draining pod can still be refused with 1013 |
| R15 NFR-04 window | **DECIDED (owner, 2026-12-14): MET** | NFR-04 is verified over a sustained load run of at least 10 minutes, with the whole-run ±20 % criterion unchanged. From Elasticsearch, every request and every pod: +13.9 % and +16.3 % in two 1,800-game runs of about 13 minutes ([PHASE5_GATE.md](PHASE5_GATE.md#load-balancing)). A shorter run can fail: the two starting pods carry the whole load for the 23–38 s before the HPA has scaled up, so their excess shrinks only as the run gets longer. Every 10 s slice is within 2.4 %. ELK must be up for the load test, because pod logs rotate |
| R16 per-request balancing | **RESOLVED** | ingress-nginx balances each decision (SRS 5 and Appendix D corrected). The ExternalName Service it first used was removed (AVD-KSV-0108) |
| R17 NFR-12 RAM | **DECISION NEEDED** | The WSL VM is 7.4 GiB (`.wslconfig` empty). Everything, ELK included, ran within it on 2026-12-14, with about 2.5 GB available during the load test |
| R18 Appendix C ngrok unit | **DECISION NEEDED** | The running unit differs from Appendix C |
| R19 Trivy | **NO CHANGE NEEDED** | |
| R20 notification | **NO CHANGE NEEDED** | The build log and archived `notification.json` notify; Telegram is optional |
| R21 CR-11 demo change | **DECISION NEEDED** | A faster-Minotaur demo needs a measured setting |
| R22 SRS 10.2 pipeline time | **MET** | App builds 12–19: 133–210 s, under 5 minutes |

## FR-M-13 and FR-M-14: exact wording

Both were applied to `SRS.md` with the documentation corrections. Unlike the
others, each adds a case to the requirement, so they are set out here, for
the owner to confirm or revert.

| Requirement | Before | Now |
|---|---|---|
| FR-M-13 | "A model that passes all gates shall be baked into a `minotaur` image tagged `model-<build>` and rolled out to Kubernetes" | "…tagged `model-<build>` (an approved model promoted unchanged: its own `model_version`) and rolled out to Kubernetes" |
| FR-G-14 acceptance | "…and `model-<build>` of the deployed model image from Phase 4" | "…and from Phase 4 the deployed model's version: `model-<build>`, or an approved model's own version (FR-M-13)" |
| FR-M-14 | "The model pipeline shall run on every push that changes `model/`, and on a schedule at 02:00" | "…on every push that changes `model/` or `features/`, and on a schedule at 02:00. A push under `model/approved/` promotes that approved model instead of training" |

**What this implies.**

- **FR-M-13.** The production image is `minotaur:model-p4c-r2`, not
  `model-<build>`. The UI label, the image tag and the model's
  `model_version` agree, and the image still goes through every gate.
  Re-tagging it `model-5` would make the label and the tag disagree, or
  require changing the frozen artifact. Reverting the wording would make
  the deployed system non-compliant without changing it.
- **FR-M-14, `features/`.** The feature module is shared by training and
  serving (FR-M-23), so a change to it re-runs the model gates. That means
  more model builds, and no change to what a build checks.
- **FR-M-14, `model/approved/`.** A model committed under `model/approved/`
  can reach production **without being retrained by the pipeline**. It is
  still re-measured by the quality, fun and latency gates, and refused if any
  fails. That is how `model-p4c-r2` was deployed (model build 5). It also
  means that whoever can push to `model/approved/` can propose a production
  model, so that path needs the same review as code.
- **FR-M-14, 02:00.** The wording is unchanged and the schedule is
  suspended by decision (R12): that part is not met.

## The original proposal

Each item below states:

- where the implementation, as frozen in `7def85f` plus the Phase 5/6
  infrastructure (`a0bb8bf`..`2739263`), differs from the written SRS;
- why it differs;
- the smallest wording change that would make the SRS true.

Accepting, rejecting or rewording each item is a team decision. Items
R1–R9 come from the gameplay and model decisions of Phases 4b/4c, already
listed as "Decisions needed" in [PHASE4_GATE.md](PHASE4_GATE.md) and
restated here so the list is complete. Items R10 onwards come from this
integration.

Nothing in the game or the model is changed by any item here. Every item
updates the SRS to the frozen system, never the other way round.

## Gameplay rules (Phase 4b/4c, frozen)

| # | SRS | Implemented (frozen) | Proposed wording |
|---|---|---|---|
| R1 | FR-G-03: "one is chosen at random as active" | `game.active_exit: furthest`: the exit furthest from the player's start is active | "…one is chosen as active at game start: the exit furthest from the player's start cell (`game.active_exit`)" |
| R2 | FR-G-06 / 3.2: player speed 0.6, Minotaur 0.6 | Player 0.81, Minotaur 0.8. The loader refuses `player.speed <= minotaur.speed` | Add: "the player is always faster than the Minotaur; the loader rejects a configuration that breaks this". Update the 3.2 starting values |
| R3 | FR-G-17: start cells at least 12 from every exit, random | 12 start cells, each with exactly one furthest exit, shared 4/4/4 between the exits (`level.start_cell_count: 12`, `start-balance` validation) | "…chosen at random from 12 valid start cells, each with a single furthest exit, shared equally between the three exits" |
| R4 | FR-G-20: Minotaur start anywhere far enough | Within `minotaur.start_radius` 6 cells of the maze centre, and far enough from the player | Add the start radius |
| R5 | FR-M-03: "patrol between the three exits" | The ML Minotaur waits on the player's predicted **path** (path prediction, `mazecore/intercept.py`). The rule-based Minotaur still patrols | "With no recent sighting or noise, the ML Minotaur moves to the player's predicted path; the rule-based Minotaur patrols between the exits" |
| R6 | FR-G-13 / Appendix E: the Minotaur is seen only in line of sight | The `end` message carries `minotaur` (its cell) after an **escape**, drawn behind the result overlay. Nothing is revealed while a game runs | Add to Appendix E's `end` message: "`minotaur`: the Minotaur's cell after an escape, else null" |
| R7 | FR-M-07 / 6.3 step 1: train from Elasticsearch step events | `model-p4c-r2` was trained on games **simulated in process under `config/game.yaml`** (`trainer simulate`). The Phase 3 dataset was recorded under old rules and an old maze, and `train` refuses it | "…from verified dataset runs in Elasticsearch, or from games simulated under the committed `config/game.yaml` (`trainer simulate`); the metadata records which" |
| R8 | FR-M-18 at 10 % game time | Now passes 10/10 checkpoints. No change needed | — |
| R9 | 3.2 table: starting values | The values in `config/game.yaml` (0.81/0.8, hearing 15, no through-walls hearing, memory 5 s, 45 s limit) | Replace the "starting value" column with the committed values |

## Pipeline and deployment (this integration)

| # | SRS | Implemented | Why | Proposed wording |
|---|---|---|---|---|
| R10 | FR-M-13: image tagged `model-<build>`; FR-G-14 acceptance: model label `model-<build>` | Train mode: `model-<build>`. Promote mode: the approved model's own version, e.g. `model-p4c-r2`, which is also its `model_version` | The frozen model's metadata says `model-p4c-r2`. Retagging it `model-<build>` would make the UI label and the image tag disagree, or require changing the artifact | "…tagged `model-<build>`, or, for an approved model promoted unchanged, with its own `model_version`. The model label equals the image tag" |
| R11 | FR-M-14: runs on pushes that change `model/` | Also `features/` (Phase 4). A push that adds `model/approved/<version>/` runs **promote**, not train | Promotion of an approved artifact without retraining | Add "…and promotes an approved model committed under `model/approved/`" |
| R12 | 6.3 step 1 + nightly 02:00 | The nightly run (train, Elasticsearch) fails at Train until a dataset recorded under the Phase 4c rules exists. `DATA_SOURCE=simulate` is available | See R7 | Either record a Phase 4c dataset (datagen job; approval) and list it in `model/config.yaml`, or make simulate the nightly source. Team decision |
| R13 | FR-D-15: "The trainer shall run as a Kubernetes Job" | The trainer runs as a container on the Jenkins agent, like every other pipeline tool | A Job would need the dataset and model artifacts moved in and out of the cluster, for no gain on one node | "The trainer runs as a container in the model pipeline; Filebeat as a DaemonSet" |
| R14 | NFR-05: "zero dropped games during a rollout" | A game in progress always finishes on its old pod (drain). A **new** game sent to a pod that has just started draining is refused with WebSocket close 1013, and the player starts again. There is no automatic client retry | A retry would change the frontend, which is frozen | "Zero games in progress dropped. A game start refused by a draining pod (1013) is reported separately", or approve a client retry on 1013 |
| R15 | NFR-04: verified by the Kibana requests-per-pod panel | Also computed from the pods' own logs by `ops/request_distribution.py`, over the steady window after scaling | Pods added mid-run serve less by construction. ELK may be stopped during the load test (R17) | "…within ±20 % of the mean over a steady window at constant replica count" |
| R16 | NFR-04 assumption: per-request balancing | kube-proxy balances **connections**. The game server reuses keep-alive connections to the minotaur Service | — | If the load test fails ±20 %, the options are: (a) the game's HTTP client opens a fresh connection per decision, or limits the connection lifetime (game code change, approval); (b) a service mesh or headless Service with client-side balancing (more infrastructure); (c) accept per-connection balancing and record the measured spread. No option is applied |
| R17 | NFR-12 / 7.1: 13 GB for Linux | The WSL VM has 7.4 GiB (the WSL default). Minikube 6 GB + ELK 3.3 GB + Jenkins 1.5 GB do not fit together | Host configuration | Set WSL memory to 13 GB (`.wslconfig`, approval), or record that the load test runs with ELK stopped |
| R18 | FR-D-03 / Appendix C: `ngrok.service` with `Restart=on-failure`, installed by the `jenkins` role | The running unit runs as user `suryans`, `Restart=always`, config in `~/.config/ngrok/ngrok.yml`. The `jenkins` role verifies it and can install the Appendix C unit (`jenkins_manage_ngrok`, opt-in) | Installed by hand in Phase 0 | Either apply the role's unit (approval; needs the ngrok token in the vault), or amend Appendix C to the running unit |
| R19 | 6.2 step 9 Trivy "reports only" | As specified. Implemented as a stage that can turn UNSTABLE, never FAILED | — | None |
| R20 | 6.2 step 13 "Notify the result" | Always logged and archived as `notify/notification.json`. Telegram delivery only with the optional credentials | Credentials are yours to add | "…notified in the build log and, when configured, by Telegram" |
| R21 | CR-11 / demo step 3: push a Minotaur speed change, "a visibly faster Minotaur" | With the player always faster (R2) and the ML Minotaur at 56.7 %, near the 60 % ceiling, a faster Minotaur needs a faster player too. Whether, say, 0.9/0.91 stays inside the band is **not measured**. 0.7/0.71 measured 49.5 % (Phase 4c sweep, 200 games): visibly **slower**, inside the band | Frozen balance | Demo a measured change (0.7/0.71: slower Minotaur, fun check passes) and a deliberately broken one (demo step 5). Or measure 0.9/0.91 first (a local fun-check on a scratch config; approval, since it explores balance) |
| R22 | 10.2: pipeline under 5 minutes | Not measured for the current pipeline. Run #9 took 177.8 s and stopped early | — | Measure at A4 (since measured: see the status table) |
