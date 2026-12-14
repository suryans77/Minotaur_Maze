# Project checklist (live)

## Project status: IMPLEMENTATION COMPLETE, DEPLOYMENT VERIFIED (2026-12-14)

- **Deployed:** app build **#20**, commit `ea00a2f`: `game`, `minotaur` and
  `frontend` at `:20`. Model **`model-p4c-r2`** (`model.txt` `fa5c9d9d…`),
  checked in every pod by `ops/verify-model.sh` after build 20 and again
  after the 2026-12-14 rollback test.
- The engineering work is closed. The automated Phase 4–6 gates pass, with
  the limitations listed below. The SRS was reconciled with the delivered
  system at the owner's instruction: no reconciliation item is open
  ([SRS_RECONCILIATION.md](SRS_RECONCILIATION.md)).
- Human deliverables are **not** complete: H1–H3 and H6 remain (below).
- Commits after `ea00a2f` change documentation only. Pushing them starts a
  rebuild of the same code: app build #21 for the closure documentation.

Updated **2026-12-14**. Every row says what evidence exists. A gate counts as
passed only with a runtime result; an implementation or a dry run is not
enough. Statuses: PASS, FAIL, PENDING APPROVAL, PENDING USER ACTION, HUMAN
TASK, NOT RUN.

- The `A` numbers are approvals: [APPROVALS.md](APPROVALS.md).
- The `H` numbers are human tasks: [HUMAN_TASKS.md](HUMAN_TASKS.md).
- The evidence logs are git-ignored, in `ops/out/` (the directory named in
  each row). The Jenkins consoles are in `ops/out/jenkins/`.

## Gate map

| Gate | Status | Evidence |
|---|---|---|
| **P4 G1**: model deployed by Jenkins; version in the UI and Kibana | **PASS** | `minotaur-model` #5 (promote, SUCCESS). `ops/verify-model.sh model-p4c-r2` (2026-12-11, `elk-20261211T164827Z`; re-run 2026-12-14): `model.txt` `fa5c9d9d…` in every pod, `/api/info` `model-p4c-r2`, 4,086 Kibana events in the last hour |
| **P4 G2**: a build blocked by a gate, in Jenkins | **PASS** | `minotaur-model` #6 (`GATE_TEST=untrained`): quality FAIL 36.7 % vs 45.7 %; nothing built, published or deployed |
| **P4 G3**: fun 40–60 % | **PASS** | 56.67 % (34/60) in model builds #1 and #5, and in the app's fun check (#12); 56.7 % in 1,000 games (Phase 4c) |
| **P4 G4**: quality beats the baseline | **PASS** | 0.4569 vs 0.0192; 10/10 checkpoints above 33.3 % (model builds #1 and #5) |
| **P4 G5**: ML beats rule-based | **PASS** (Phase 4c record) | 56.7 % vs 28.0 % in 1,000 games (`docs/phase4c/ablation-1000.json`) |
| **P4 G6**: fallback | **PASS** (Compose and Minikube) | `fallback-20261211T164402Z`: minotaur at 0, 12/12 games complete, 770 `error` fallbacks |
| **P4 latency**: p95 < 20 ms | **PASS** | Pipeline gate p95 2.954 ms (model #5, 0.5 CPU); on the cluster under 1,800 games p95 2.67 ms and 3.16 ms (`load-20261214T115056Z`, `load-20261214T121130Z`). One pod alone at 40 games: p95 5.4 ms at the 1-CPU limit (`latency-20261214`); it was 162.7 ms at the old 0.5 CPU |
| **P5**: scales to ≥ 6 pods, p95 < 20 ms | **PASS** | `load-20261214T115056Z` and `load-20261214T121130Z`: 2 → 10 pods (10 Ready 35 s after the start in run B), p95 2.67 / 3.16 ms, 1,800/1,800 games each. Earlier `load-20261211T163232Z`: 2 → 10, p95 2.62 ms |
| **P5**: requests spread within ±20 % | **PASS** (whole run, every pod, Elasticsearch; sustained run ≥ 10 min, owner decision R15) | Run A worst +13.9 %, run B worst +16.3 %; every 10 s slice within 2.4 %. History: +172.4 % FAIL before A5b (`load-20261211T162021Z`); +44 % whole-run FAIL after it (`load-20261211T163232Z`), fixed by faster scale-up (`bab3e9c`). A run shorter than about 6 minutes still fails the whole-run reading: SRS_RECONCILIATION R15 |
| **P5**: zero dropped games during a deploy | **PASS** (2026-12-11; re-run on build 20, 2026-12-14) | `zdt-*-20261211*` and `zdt-*-20261214*`: 12/12 games each, 0 dropped, 0 refused, every poll 200; no `error` fallback in Elasticsearch |
| **P5**: rollback in one command | **PASS** (2026-12-11; re-run 2026-12-14) | `rollback-20261211T160605Z`: undo to the rule-based `:8` and back, about 10 s each. `rollback-20261214T140152Z`: `:20` → `:19` → `:20`, about 60 s each with 8 pods; model checksum verified after |
| **P5**: no plaintext secrets; Vault | **PASS** | gitleaks 0. `ops/leak-check.sh --jenkins 10` (2026-12-14): 0 hits. `vault.yml` encrypted in Git (`87b022f`); Jenkins credential `ansible-vault-password` used by model builds #1 and #5 |
| **P5**: seven Ansible roles from a short `site.yml` | **PASS** | `a14-20261214T105658Z`: `site.yml --check --diff` with the vault, `ok=51 changed=0 failed=0`, every role |
| **P6**: docs, diagrams, traceability, reconciliation, demo pack | **PASS** (written and cross-checked) | `docs/`. `SRS.md` reconciled with the delivered system (corrections, owner decisions, and the reconciliation applied at close, each listed in `SRS.md`) |
| **P6**: clean-machine rebuild | **PASS** (isolated stack); fresh machine **NOT RUN** | `clean-rebuild-20261211T140822Z` |
| **P6**: notifications | **PASS** (build log and archive); Telegram **PENDING USER ACTION** (optional, A12) | `ci/notify.sh` output in every console since app #11 |
| **P6**: drift experiment | **DEFERRED**, not run (it trains a separate model) | `drift-20261211T141143Z/PLAN.md` |
| **P6**: playtest, cross-explain, rehearsals, screenshots | **HUMAN TASK** (H1–H3, H6) | Procedures and evidence templates in HUMAN_TASKS. H4 video: not required. H5 commits by all: reported complete by the owner, not checked here |

## Completed and verified

- Test suites match the baseline:
  - mazecore 365, features 15, game 157, minotaur 28;
  - simbots 48, model 60 + 1 skipped, ELK 27;
  - ops 18 (12 before the Elasticsearch and per-slice modes of
    `ops/request_distribution.py`).
- Ruff is clean, and shellcheck is clean on every new script.
- The 226 frozen gameplay and ML files are byte-identical to the baseline
  (`frozen_baseline.sha256`). The approved `model.txt` is `fa5c9d9d…`.
- All three Jenkinsfiles pass Jenkins' own validator.
- Both jobs ran live: `minotaur-maze` #10–#20, `minotaur-model` #1–#11.
  App #16–#20 were SUCCESS; #20 (`ea00a2f`, documentation on top of #19) is live: `game`, `minotaur` and
  `frontend` at `:20`. Model #7, #9, #10 and #11 were NOT_BUILT, correctly,
  because nothing under `model/` or `features/` changed. After #17,
  `ops/verify-model.sh model-p4c-r2` passed every check.
- Final audit, 2026-12-14 (`ops/out/final-audit-20261214T110718Z`, repeated
  after the fixes below): every suite at its count; ruff, shellcheck and
  gitleaks clean; the server dry run of `k8s/` exits 0; leak check 0 hits;
  226/226 frozen files match.
- `main` is pushed (normal push, no force).
- Live: the HPA, PDBs, `startupProbe`, `preStop`, 2-replica game and
  frontend, Trivy stage, notifications, promote mode, Service verification,
  the `config_hash` comparison, the `secrets` role (check mode) and the
  `jenkins` role (check mode).
- Kibana matches Git: 42 saved objects, 4 dashboards. All 3 alert rules are
  enabled; the accuracy rule's check passes.

## Fixed on 2026-12-14

| Item | Before | After |
|---|---|---|
| NFR-04 over the whole load run | +44 % FAIL: the HPA added pods 56–71 s into a 228 s run | +13.9 % and +16.3 % PASS: metrics every 15 s and HPA +8 pods per step (`bab3e9c`), 1,800-game run, verdict from Elasticsearch (`c87d7d5`, `40ee625`) |
| One pod serving 40 games | p95 128.6–162.7 ms at 0.5 CPU, FAIL | p95 5.4 ms at the 1000m limit (`6756b7b`); the request stays 50m |
| Frontend image | Alpine 3.21.3 (end of life): 3 CRITICAL, 77 HIGH | `nginx:1.30-alpine`, Alpine 3.24.4: 0 CRITICAL, 3 HIGH (`a0bea20`) |
| AVD-KSV-0108 (ExternalName Service `minotaur-lb`) | HIGH | Gone: the game calls the ingress controller by its DNS name (`a170488`, `78c6467`) |
| Nightly model training | Failed every night at Train | 02:00 schedule suspended (`621d84d`); FR-M-14's nightly run is **not met**, R12 |

## Failed or known-broken (reported, not hidden)

| Item | State |
|---|---|
| A minotaur rollout scales the HPA up for a few minutes | New pods' start-up CPU counts against the 50m request: 2 → 3 → 8 during the 2026-12-14 rollouts, back to 2 after the 180 s stabilisation. Harmless; a larger CPU request would avoid it |
| NFR-04 over a short load run | A run shorter than about 6 minutes fails the whole-run reading: the two starting pods carry the load for the 23–38 s until scale-up. The balancer itself is even in every 10 s slice. SRS_RECONCILIATION R15 |
| App builds #10, #11 | FAILURE at the fun check (30.0 % against the rule-based production model), before the model was promoted. Expected ordering, nothing deployed |
| App builds #12–#14 | UNSTABLE: `app_deployed` could not reach ELK while it was stopped. #15 SUCCESS |
| Model build #1 | UNSTABLE by design: game and model config hashes differed until app #12 |
| Model build #2 | FAILURE: a push ran train mode (fixed in `e274b6a`) |
| Nightly `MODE=train` (FR-M-14, 02:00) | **Suspended by the owner's decision (R12); not met.** It failed at Train: `model/config.yaml` (frozen) lists only Phase 3 datasets. `model-p4c-r2` stays in production; no automatic replacement. Push-triggered builds still run |
| Frontend image | 3 HIGH: one BusyBox CVE (CVE-2026-140044) in `nginx:1.30-alpine`, fixed in 1.37.0-r32 but not yet in the upstream image. `docker build --pull` takes it when it is |
| game and minotaur images | 58 HIGH each from `python:3.11-slim` (Debian 13.8); 11 have Debian fixes not yet in the upstream image (checked 2026-12-14). The Dockerfiles are frozen |
| ansible-lint | 15 `var-naming[no-role-prefix]` findings in `k8s_cluster`, pre-existing, unchanged |
| Trivy repository scan (report only) | 0 vulnerabilities. Misconfigurations in the tracked tree: 3 HIGH, 10 MEDIUM, 10 LOW (`ops/out/trivy-20261214/`). The HIGH ones: `k8s/filebeat.yaml` KSV014 and KSV118 (the DaemonSet reads host logs as root), `mazecore/Dockerfile` DS002 (test-only base stage, frozen) |
| After a WSL or Docker Desktop restart | Minikube must be started again by hand. See [OPERATIONS.md](OPERATIONS.md) |

## Still open

- **DECIDED (owner, 2026-12-14):** R12 (nightly stays suspended), R15
  (NFR-04 over a sustained run of at least 10 minutes).
- **APPLIED (owner's instruction, 2026-12-14):** every other reconciliation
  item; R10/R11 (FR-M-13, FR-M-14 wording) confirmed. No decision is open.
- **DEFERRED:** drift experiment. **OPTIONAL:** A13 (`.wslconfig`).
- **WAITING ON UPSTREAM:** the BusyBox fix in `nginx:1.30-alpine` and the
  Debian fixes in `python:3.11-slim`.
- **PENDING USER ACTION:** A12 Telegram credentials (optional).
- **NOT RUN:** `site.yml` on a fresh machine.

## Human-only

H1 playtest, H2 three cross-explain sessions and H3 two clean rehearsals
are **HUMAN TASK**: not done, and not marked done here. H4, the recorded
demo, is not required (the owner's decision). H5, commits by every member,
is reported complete by the project owner and was not checked by this
review. H6, the pipeline screenshots, is deferred to the report. See
[HUMAN_TASKS.md](HUMAN_TASKS.md).
