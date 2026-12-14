# Requirement traceability matrix

Every requirement in [SRS.md](SRS.md) (v2), as of **2026-12-14**. The basis is
`main` as pushed, with the Phase 4 integration and the Phase 5/6
infrastructure. The live runs of 2026-12-11 and 2026-12-14 are in
[PHASE4_GATE.md](PHASE4_GATE.md#live-delivery-2026-12-11-to-2026-12-14) and
[PHASE5_GATE.md](PHASE5_GATE.md).

**Status codes**, as defined for this review:

| Code | Status |
|---|---|
| **IT** | Implemented and tested |
| **INV** | Implemented but not independently verified |
| **PART** | Partially implemented |
| **NI** | Not implemented |
| **HUMAN** | Human demonstration required |
| **RECON** | Requires approved SRS reconciliation ([SRS_RECONCILIATION.md](SRS_RECONCILIATION.md)). None left: every item was applied or decided on 2026-12-14 |

Two notes on the codes:

- **"Tested"** means automated tests, a measured local run or a live run
  exist. "Live" in the Evidence column means it ran on the cluster or in
  Jenkins. Showing it to the assessors is still a rehearsal and demo task
  (HUMAN, [HUMAN_TASKS.md](HUMAN_TASKS.md)).
- **Test paths** are relative to the package, e.g. `mazecore/test/…`.
  "Local run" evidence is in the phase gate documents.

## Gameplay (SRS 3)

| ID | Requirement | Implementation | Test | Evidence | Status | Demo |
|---|---|---|---|---|---|---|
| FR-G-01 | One fixed braid maze ≥ 25×25, 10–20 % walls removed | `levels/maze.json` (seed 2238), `mazecore/tools/generate_maze.py` | `mazecore/test/test_level.py`, `test_level_validation.py` | Braid ratio 15.70 %; `generate_maze --check` (PHASE4_GATE 4c) | IT | Open the game; show `levels/maze.json` |
| FR-G-02 | ≥ 2 distinct simple routes from every start to every exit | `mazecore/mazecore/maze.py` validation | `test_level_validation.py` (app pipeline Test mazecore) | Level valid (PHASE4_GATE 4c verification) | IT | Pipeline stage "Test mazecore" |
| FR-G-03 | 3 exits, one active: the furthest from the start | `config/game.yaml` `active_exit: furthest` | `game/test/test_rules.py`, `test_session.py` | Furthest exits 4/4/4 | IT (SRS reconciled, R1) | Several games: different active exits |
| FR-G-04 | Active exit never sent to the Minotaur | `mazecore/decision_api.py` (no field; extra fields rejected) | `mazecore/test/test_shared_contracts.py`, `minotaur/test/test_app.py` | Schema test | IT | Show the Appendix D schema |
| FR-G-05 | 2-cell safe zones the Minotaur cannot enter | `mazecore/movement`, `policy` | `test_movement.py`, `test_policy.py` | Unit tests | IT | Play: the Minotaur stops at the zone |
| FR-G-06 | Player moves on scheduled ticks; Shift runs | `game/app/rules.py`, `config/game.yaml` (0.81) | `game/test/test_rules.py`, `mazecore/test/test_settings.py` | Unit tests; loader rejects player ≤ Minotaur speed | IT (SRS reconciled, R2) | Play |
| FR-G-07 | Running makes noise within 15 cells | `mazecore/perception` | `test_perception.py` | Unit tests | IT | Run near the Minotaur |
| FR-G-08 | Sight only along straight unobstructed corridors | `mazecore/perception` | `test_perception.py` | Unit tests | IT | Play |
| FR-G-09 | ≤ 1 cell per tick, scheduled; no idling > 3 s | `game/app/rules.py`, `mazecore/policy` | `test_rules.py`, `test_policy.py` | Unit tests | IT | — |
| FR-G-10 | Removed in v2 (smoke bomb) | — | — | — | — | — |
| FR-G-11 | Win, loss, timeout or abandoned | `game/app/session.py` | `test_session.py`, `test_ws.py` | Unit tests | IT | Play to an escape and a catch |
| FR-G-12 | 10 ticks/s over WebSocket, Appendix E | `game/app/session.py`, `protocol` | `test_protocol.py`, `test_ws.py`, `test_time_scale.py` | Unit tests | IT | Browser dev tools |
| FR-G-13 | Whole maze visible; Minotaur only in line of sight | `frontend/site/game.js`, `game/app/session.py` | `test_session.py`, `frontend/test/*.mjs` | End reveal after escape (PHASE4_GATE 4c) | IT (SRS corrected, R6) | Play |
| FR-G-14 | UI shows timer, build and model version | `game/app/main.py` `/api/info`, frontend | `game/test/test_app.py`; app pipeline smoke test | Live: `/api/info` reports `model-p4c-r2` (app builds 15–20) | IT (SRS corrected, R10) | Refresh after a deploy |
| FR-G-15 | Nickname only | frontend, `game/app/session.py` | `test_protocol.py` | Unit tests | IT | Start a game |
| FR-G-16 | Removed in v2 (leaderboard) | — | — | — | — | — |
| FR-G-17 | Random start cell, ≥ 12 from every exit | `mazecore/maze.py` (12 cells, 4/4/4) | `test_level.py`, `test_level_validation.py` | Balanced selection tests | IT | — |
| FR-G-18 | Timeout at `max_duration` ticks; ≤ grace − 10 s | `game/app/rules.py`; `k8s/game.yaml` | `game/test/test_drain_budget.py` | 45 s + 10 ≤ 60 | IT | — |
| FR-G-19 | Abandon on disconnect; drain lets games finish | `game/app/session.py`, `drain.py` | `test_ws.py`, `test_drain_budget.py` | Unit tests; live rollout of game under 12 games: 0 dropped (A6) | IT | Close a tab mid-game; A6 |
| FR-G-20 | Random Minotaur start, far enough from the player, within `start_radius` of the centre | `mazecore/maze.py`, `config/game.yaml` `start_radius: 6` | `test_level.py`, `test_rule_settings.py` | Unit tests | IT (SRS reconciled, R4) | — |

## Minotaur AI and MLOps (SRS 4)

| ID | Requirement | Implementation | Test | Evidence | Status | Demo |
|---|---|---|---|---|---|---|
| FR-M-01 | Chase with A* in sight | `mazecore/policy.py`, `intercept.py` | `test_policy.py`, `test_intercept.py` | Unit tests | IT | Play |
| FR-M-02 | Predict exit, intercept on the route | `mazecore/intercept.py`, `features/predictor.py` | `test_intercept.py`, `minotaur/test/test_ml.py` | G5: 56.7 % vs 28.0 % | IT | Kibana model dashboard; ablation |
| FR-M-03 | Nothing recent: ML to the predicted path; rule-based patrols | Rule-based patrols; ML waits on the predicted path | `test_policy.py`, `test_intercept.py` | Phase 4c | IT (SRS reconciled, R5) | — |
| FR-M-04 | Decision p95 < 20 ms | `minotaur/app/main.py` | `trainer latency` (gate) | Live: p95 2.67 / 3.16 ms under 1,800 games with the HPA (2026-12-14). One pod alone at 40 games: 5.4 ms at the 1000m limit (162.7 ms at the old 0.5 CPU) | IT | Load test |
| FR-M-05 | Every response carries `model_version` | `minotaur/app/main.py`, `decision_api.py` | `test_shared_contracts.py`, `minotaur/test/test_app.py` | Unit tests | IT | `/api/info`; any decision event |
| FR-M-06 | 4 bots; purposeful train, aimless evaluate; ≥ 300 cold-start games | `simbots/simbots/bots.py`; `model/config.yaml` | `simbots/test/test_bots.py`, `model/test/test_data.py` | 1,200 purposeful + 200 aimless in the evaluation set | IT | — |
| FR-M-07 | Elasticsearch window or simulated games; split by game | `model/trainer/data.py` (`fetch`), `simulate.py` | `test_data.py`, `test_simulate.py` | Overlap 0. The p4c model trained on simulated games | IT (SRS reconciled, R7) | — |
| FR-M-08 | Training settings in `model/config.yaml` | `model/config.yaml`, `trainer/config.py` | `test_config.py` | Unknown keys rejected | IT | Show the file |
| FR-M-09 | Model metadata: commit, build, window, rows, metrics | `trainer/train.py` | `test_train_evaluate.py` | `metadata.json` of `model-p4c-r2` (commit recorded as `uncommitted`: trained before commit) | PART (commit field) | `docker run … cat metadata.json` |
| FR-M-10 | Quality gate | `trainer/gates.py` | `test_gates.py` | 45.69 % vs 1.92 % (Jenkins model #1, #5); blocked a weak candidate (#6) | IT | Jenkins Gates stage |
| FR-M-11 | Fun gate 40–60 % over > 50 games | `trainer/gates.py` | `test_gates.py` | 56.67 % (34/60) in Jenkins model #1 and #5 | IT | Jenkins Gates stage |
| FR-M-12 | Latency gate p95 < 20 ms | `trainer/loadtest.py`, `Jenkinsfile.model` | `test_gates.py` | p95 2.954 ms under pod limits (Jenkins model #5) | IT | Jenkins Gates stage |
| FR-M-13 | Passing model baked into `minotaur:model-<build>` and rolled out | `Jenkinsfile.model`, `deploy-model.yml` | Jenkinsfile validated (Jenkins converter); deploy role lint | Live: model #5 built `minotaur:model-p4c-r2` and rolled it out | IT (SRS corrected, R10: tag is the model version) | Model build console |
| FR-M-14 | Runs on push to `model/` and at 02:00 | `Jenkinsfile.model` triggers and Checkout | — | Push trigger fires (#2–#10). The 02:00 trigger ran and failed at Train every night, so it is suspended (`621d84d`) | IT (push); 02:00 **not met**: suspended by decision (R12) | Push under `model/` |
| FR-M-15 | Previous model image kept; `rollout undo` | `revisionHistoryLimit: 5`, change-cause annotation, `ops/rollback.sh` | — | Live: `rollout undo` both ways, 2026-12-11 (to rule-based `:8`) and 2026-12-14 (`:20` → `:19` → `:20`) | IT | `ops/rollback.sh` |
| FR-M-16 | Live accuracy per model version; alert at −10 points | `mazecore/eventlog.py` outcome events; `elk/kibana/alerts/rule-minotaur-model-accuracy.json` | `elk/test/test_elk_config.py`, `check_accuracy_alert.py` | Live: rule enabled, `check_accuracy_alert` PASS (A9) | IT | Kibana model dashboard |
| FR-M-17 | `source` and `bot_style` tags | Logstash pipeline; game events | `elk/test/test_elk_config.py` | Phase 3 | IT | Kibana filter |
| FR-M-18 | Beat nearest exit at 50 %; floor throughout | `features/predictor.py`, `trainer/evaluate.py` | `test_train_evaluate.py` | 10/10 checkpoints; 45.7 % vs 1.9 % | IT | Gate log |
| FR-M-19 | ML out-catches rule-based | `trainer ablation` | `model/test/test_pipeline.py`, `test_simulate.py` | 56.7 % vs 28.0 % (Phase 4c record) | IT | Show the ablation table |
| FR-M-20 | Sweep 200 games per combination | `trainer sweep` | `model/test/test_pipeline.py`, `test_config.py` | Phase 4c sweep | IT | — |
| FR-M-21 | Removed in v2 | — | — | — | — | — |
| FR-M-22 | Fallback on error, deadline, illegal move, config mismatch | `game/app/decider.py`, `session.py` | `game/test/test_decider.py`, `model/test/test_fallback.py` | G6 on Compose: 16/16 games. On Minikube: 12/12 games, 770 `error` fallbacks (A8) | IT | A8 |
| FR-M-23 | One shared feature module | `features/` | `features/test/test_features.py` (train/serve identity) | Schema `7835153e68c62c02` | IT | — |
| FR-M-24 | Stateless decision API | `minotaur/app/main.py`, `mazecore/decision_api.py` | `test_shared_contracts.py` | Any pod answers; 10 pods within ±20 % over a 1,800-game run | IT | Load test |

## DevOps (SRS 6)

| ID | Requirement | Implementation | Test | Evidence | Status | Demo |
|---|---|---|---|---|---|---|
| FR-D-01 | One GitHub repo for everything | Repository | — | — | IT | Repo tree |
| FR-D-02 | Feature branches and PRs; every member commits | Team process | — | Commit history | HUMAN | GitHub insights |
| FR-D-03 | Webhook via ngrok starts Jenkins in 10 s | ngrok systemd unit; `jenkins` role verifies it | `jenkins` role checks | Running unit is SRS Appendix C (`Restart=always`) | IT (SRS reconciled, R18) | Push, watch Jenkins |
| FR-D-04 | Dockerfile per service, slim, non-root, health check | `*/Dockerfile` | Docker test stages | Clean rebuild PASS | IT | — |
| FR-D-05 | One-command Compose stack | `docker-compose.yml` | `ops/clean-rebuild.sh` | Isolated stack healthy; 4 bot games complete | IT | `docker compose up` |
| FR-D-06 | ELK Compose with heap caps and security on | `docker-compose.elk.yml` | `elk/test` | Live: recreated with data kept (A9); restarted 2026-12-14 | IT | A9 |
| FR-D-07 | Seven Ansible roles | `ansible/roles/*` (7) | `ansible-lint`, syntax check | PASS | IT | `ls ansible/roles` |
| FR-D-08 | `site.yml` provisions; `deploy.yml` deploys | `ansible/site.yml`, `deploy.yml` | Syntax check; `site.yml --check` on the live machine | `ok=51 changed=0` (A14); `deploy.yml` in every app build | IT (check mode); fresh machine NOT RUN | — |
| FR-D-09 | Secrets only from the encrypted vault | `secrets`/`elk` roles, `vault-init.sh` | Dummy-value scratch tests; live vault | `vault.yml` encrypted in Git; used by model deploys | IT | `ansible-vault view` |
| FR-D-10 | game and minotaur ≥ 2 replicas, ClusterIP, requests/limits | `k8s/game.yaml` (2), `k8s/hpa.yaml` (min 2); minotaur 50m/96Mi requests, 1000m/192Mi limits | Server dry run | Live: 2 Ready each | IT | `kubectl get deploy` |
| FR-D-11 | Ingress: cookie affinity, long WebSocket timeout | `k8s/ingress.yaml` | Phase 2/3 | Live | IT | — |
| FR-D-12 | HPA minotaur 2–10 at 35 % | `k8s/hpa.yaml` (+8 pods per 15 s; metrics-server every 15 s) | Live: 2 → 10 under load, 10 Ready 35 s after the start | IT | `kubectl get hpa -w` |
| FR-D-13 | Removed in v2 | — | — | — | — | — |
| FR-D-14 | Removed in v2 | — | — | — | — | — |
| FR-D-15 | Trainer in the model pipeline; Filebeat DaemonSet | Filebeat DaemonSet `k8s/filebeat.yaml` (kube-system, `k8s_cluster` role); trainer in Jenkins | — | Model builds #1, #5 | IT (SRS reconciled, R13) | — |
| FR-D-16 | RollingUpdate, `maxUnavailable` 0, `maxSurge` 1 | `k8s/*.yaml` | Dry run; live rollouts | 0 dropped games (A6) | IT | A6 |
| FR-D-17 | Readiness until model and config loaded | readiness + startup probes | `minotaur/test/test_app.py` | Live rollouts (A6) | IT | — |
| FR-D-18 | game `preStop` drain, 60 s grace | `k8s/game.yaml`, `game/app/drain.py` | `test_drain_budget.py` | Unit tests; live rollout (A6) | IT | A6 |
| FR-D-19 | Removed in v2 | — | — | — | — | — |
| FR-D-20 | Vault stores ES creds, Kibana key, notification token (AES-256) | `vault.example.yml`, `vault-init.sh` | Scratch round trip; live vault | AES256 vault committed (`87b022f`); the notification token is empty (Telegram optional) | IT | `ansible-vault view` |
| FR-D-21 | Jenkins holds the vault password, Docker Hub token, notification token | `runAnsible()`, `notifyResult()` in both Jenkinsfiles | Jenkins converter validation | `ansible-vault-password` and `dockerhub-creds` used live; Telegram credentials not created (optional, A12) | PART (A12) | Jenkins credentials page |
| FR-D-22 | `secrets` role → Kubernetes Secrets | `roles/secrets` | Stub-kubectl test (dummy values) | Checked in check mode only (A14). No pod needs a credential today (the bots and trainer that read Elasticsearch run outside the cluster), so no Secret is created and no Deployment has `envFrom` | PART | `kubectl get secret` |
| FR-D-23 | 30-game fun check when `config/game.yaml` changes | `Jenkinsfile` "Fun check" | `model/test/test_pipeline.py` | Live: refused the Phase 4c config at 30.0 % against rule-based (#10, #11); passed at 56.67 % against `model-p4c-r2` (#12) | IT | Demo step 5 |
| FR-D-24 | Config baked into the image | `game/Dockerfile` (COPY `config/`) | `game/test/test_drain_budget.py` reads the baked config against `k8s/game.yaml` | — | IT | — |

## Non-functional (SRS 7)

| ID | Requirement | Implementation | Test | Evidence | Status | Demo |
|---|---|---|---|---|---|---|
| NFR-01 | p95 < 20 ms at 40 games | HPA + minotaur limits | `ops/load-test.sh` | Live: p95 2.67 / 3.16 ms (1,800 games, HPA up to 10). One pod alone at 40: 5.4 ms at 1000m | IT | Load test |
| NFR-02 | 10 ticks/s, jitter < 20 ms | `game/app/session.py` | `test_time_scale.py` | Phase 2 | INV | Client tick log |
| NFR-03 | HPA adds pods; latency back in 2 min | `k8s/hpa.yaml` | `ops/load-test.sh`, `watch-scaling.sh` | Live: 2 → 10 pods in 35 s, p95 under 20 ms throughout | IT | `kubectl get hpa -w` |
| NFR-04 | ±20 % per pod | ingress-nginx per request (`k8s/minotaur-decide.yaml`) + HPA | `ops/request_distribution.py` (18 tests; Elasticsearch mode) | Whole run, every pod, from Elasticsearch: +13.9 % and +16.3 % PASS (1,800 games each); every 10 s slice within 2.4 %. Before: +172.4 % (no fix), +44 % whole run (slow scale-up) | IT (sustained run ≥ 10 min, owner decision R15) | Kibana platform dashboard |
| NFR-05 | Zero failed requests or dropped games in a rollout | Rolling update, drain, PDB, preStop sleeps | `ops/zero-downtime-test.sh` | Live: 0 dropped, 0 refused, every poll 200, three Deployments (2026-12-11; re-run on build 20, 2026-12-14) | IT (SRS reconciled, R14) | A6 |
| NFR-06 | Killing a pod causes no visible outage | 2+ replicas, PDB, fallback | `ops/fallback-test.sh` | Live: minotaur at 0, 12/12 games complete | IT | `kubectl delete pod` |
| NFR-07 | No plaintext secret in Git, images, manifests | gitleaks stage; `.gitignore`; `.dockerignore` allow-list | gitleaks (final audit) | Clean | IT | gitleaks stage |
| NFR-08 | Non-root; Trivy reviewed, not gating | Dockerfiles; `ci/trivy-scan.sh` | Local scan of the `:19` images | 0 CRITICAL. frontend 3 HIGH (BusyBox, waiting on upstream); game, minotaur 58 HIGH each from `python:3.11-slim` | IT | Archived report |
| NFR-09 | Input validation; illegal and too-frequent moves rejected | `game/app/protocol`, `session.py` | `test_protocol.py`, `test_ws.py`, `test_session.py`, `test_rules.py` | Unit tests | IT | — |
| NFR-10 | Independently buildable services; Ansible roles | Per-service Dockerfiles | Clean rebuild | PASS | IT | Repo review |
| NFR-11 | Model traces to commit, build, window, metrics | Metadata + `model_trained` / `model_deployed` events | `test_train_evaluate.py` | `model-p4c-r2` commit is `uncommitted` | PART (R10 note) | Metadata in image |
| NFR-12 | Whole stack within the WSL VM on the 16 GB host | SRS 7.1 | `free -h` | VM 7.4 GiB; load test with ELK up (2026-12-14) | IT (SRS reconciled, R17) | `free -h` |

## Course requirements (SRS 9)

| ID | Requirement | Status | Evidence / pending | Demo |
|---|---|---|---|---|
| CR-01 | Git and GitHub | HUMAN | Repo; commits by every member (FR-D-02) | Repo and history |
| CR-02 | Jenkins with webhook | IT | App, model and datagen jobs; pushes start builds through ngrok | Push → Jenkins |
| CR-03 | Docker and Compose | IT | Clean rebuild PASS | `docker compose up` |
| CR-04 | Ansible playbooks | IT | Deploy role in every app and model deploy; `site.yml --check` live (A14) | Deploy stage output |
| CR-05 | Kubernetes | IT | Live: Deployments, Services, Ingress, DaemonSet, HPA, PDBs | `kubectl get all` |
| CR-06 | ELK | IT | Live; every event type verified (A9) | Kibana Discover |
| CR-07 | Push triggers build | IT | App #11–#19 started by GitHub push | Pipeline stage view |
| CR-08 | Automated tests | IT | Six test stages, all PASS in the clean rebuild | Broken-test push (demo step 4) |
| CR-09 | Docker Hub push | IT | App builds 12–19 and `minotaur:model-p4c-r2` on Docker Hub | Docker Hub tags |
| CR-10 | Deploy to target | IT | App build 20 and model build 5 deployed by Ansible | `kubectl rollout status` |
| CR-11 | Change visible on refresh | HUMAN (demo) | Build label changes on every deploy (live). The demo pushes the measured 0.7/0.71 change (R21) | Demo step 3 |
| CR-12 | Logs into ELK; dashboards | IT | Four dashboards imported; Kibana matches Git (42 objects) | Dashboard walkthrough |
| CR-13 | Vault | IT | `vault.yml` AES256 in Git; Jenkins credential used live | `ansible-vault view` |
| CR-14 | Ansible roles | IT | Seven roles, short `site.yml`; 15 pre-existing `var-naming` lint findings | `roles/` |
| CR-15 | HPA and load balancing | IT | 2 → 10 pods; whole-run spread +13.9 % / +16.3 % (2026-12-14) | Load test |
| CR-16 | Live patching | IT | 0 dropped games during rollouts (A6) | Rollout during play |
| CR-17 | Innovation | IT | Fun gate in Jenkins, a blocked build (model #6), fallback, deploy markers | Blocked build |
| CR-18 | MLOps | PART | Loop live: promote, gates, deploy, rollback, monitoring. Drift story prepared, not run (needs training approval) | Drift experiment |
