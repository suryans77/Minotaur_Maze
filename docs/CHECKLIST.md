# Project checklist (live)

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
| **P4 latency**: p95 < 20 ms | **PASS** | Pipeline gate p95 2.954 ms (model #5); on the cluster under 480 games p95 2.62 ms (`load-20261211T163232Z`). One pod alone at 40 games: p95 128.57 ms, **FAIL**, which is why the HPA is required |
| **P5**: scales to ≥ 6 pods, p95 < 20 ms | **PASS** | `load-20261211T163232Z`: 2 → 10 pods, p95 2.62 ms |
| **P5**: requests spread within ±20 % | **PASS** (steady window, after A5b) | Before the fix: FAIL, +172.4 % (`load-20261211T162021Z`). After `9ef0ed2`: every pod 10.0 %, worst +0.1 % (`load-20261211T163232Z`). The whole run including scale-up is +44 % |
| **P5**: zero dropped games during a deploy | **PASS** | `zdt-game-*`, `zdt-minotaur-*`, `zdt-frontend-*`: 12/12 games, 0 dropped, 0 refused, 200/200 polls |
| **P5**: rollback in one command | **PASS** | `rollback-20261211T160605Z`: undo to the rule-based `:8` and back, about 10 s each |
| **P5**: no plaintext secrets; Vault | **PASS** | gitleaks 0. `ops/leak-check.sh --jenkins 10` (2026-12-14): 0 hits. `vault.yml` encrypted in Git (`87b022f`); Jenkins credential `ansible-vault-password` used by model builds #1 and #5 |
| **P5**: seven Ansible roles from a short `site.yml` | **PASS** | `a14-20261214T105658Z`: `site.yml --check --diff` with the vault, `ok=51 changed=0 failed=0`, every role |
| **P6**: docs, diagrams, traceability, reconciliation, demo pack | **PASS** (written and cross-checked) | `docs/`. `SRS.md` changes are PENDING APPROVAL |
| **P6**: clean-machine rebuild | **PASS** (isolated stack); fresh machine **NOT RUN** | `clean-rebuild-20261211T140822Z` |
| **P6**: notifications | **PASS** (build log and archive); Telegram **PENDING USER ACTION** (optional, A12) | `ci/notify.sh` output in every console since app #11 |
| **P6**: drift experiment | **PENDING APPROVAL** (it trains a separate model) | `drift-20261211T141143Z/PLAN.md` |
| **P6**: playtest, cross-explain, rehearsals, video, screenshots, commits by all | **HUMAN TASK** | Procedures and evidence templates: H1–H6 |

## Completed and verified

- Test suites match the baseline:
  - mazecore 365, features 15, game 157, minotaur 28;
  - simbots 48, model 60 + 1 skipped, ELK 27;
  - ops 12.
- Ruff is clean, and shellcheck is clean on every new script.
- The 226 frozen gameplay and ML files are byte-identical to the baseline
  (`frozen_baseline.sha256`). The approved `model.txt` is `fa5c9d9d…`.
- All three Jenkinsfiles pass Jenkins' own validator.
- Both jobs ran live: `minotaur-maze` #10–#16, `minotaur-model` #1–#7.
  The last push (`50b557e`) built and deployed app #16 (SUCCESS). Model #7
  was NOT_BUILT, correctly, because nothing under `model/` changed. After
  #16, `ops/verify-model.sh model-p4c-r2` passed every check.
- Final audit, 2026-12-14 (`ops/out/final-audit-20261214T110718Z`): every
  suite at its baseline count; ruff, shellcheck and gitleaks clean;
  kustomize renders 17 objects and the server dry run exits 0; leak check
  0 hits; 226/226 frozen files match.
- `main` is pushed (normal push, no force).
- Live: the HPA, PDBs, `startupProbe`, `preStop`, 2-replica game and
  frontend, Trivy stage, notifications, promote mode, Service verification,
  the `config_hash` comparison, the `secrets` role (check mode) and the
  `jenkins` role (check mode).
- Kibana matches Git: 42 saved objects, 4 dashboards. All 3 alert rules are
  enabled; the accuracy rule's check passes.

## Failed or known-broken (reported, not hidden)

| Item | State |
|---|---|
| One pod serving 40 games | p95 128.57 ms, **FAIL** (by design, this needs the HPA) |
| NFR-04 over the whole load run, including scale-up | +44 %, **FAIL**. Pods that join mid-run start behind. The steady window passes |
| App builds #10, #11 | FAILURE at the fun check (30.0 % against the rule-based production model), before the model was promoted. Expected ordering, nothing deployed |
| App builds #12–#14 | UNSTABLE: `app_deployed` could not reach ELK while it was stopped. #15 SUCCESS |
| Model build #1 | UNSTABLE by design: game and model config hashes differed until app #12 |
| Model build #2 | FAILURE: a push ran train mode (fixed in `e274b6a`) |
| Nightly `MODE=train` from Elasticsearch | Will fail at Train: the recorded datasets are Phase 3 rules. A team decision (SRS_RECONCILIATION R12). Production is never touched by a failed train |
| Frontend image | 3 CRITICAL CVEs from its Alpine 3.21.3 base image, which is past end of life. Pre-existing; the fix is a base-image update, your decision |
| ansible-lint | 15 `var-naming[no-role-prefix]` findings in `k8s_cluster`, pre-existing, unchanged |
| Trivy repository scan (report only) | 0 vulnerabilities. Misconfigurations: 4 HIGH, 14 MEDIUM, 10 LOW. The HIGH ones: `k8s/filebeat.yaml` KSV014 and KSV118 (the DaemonSet reads host logs as root), `mazecore/Dockerfile` DS002 (test-only base stage), and, new with the NFR-04 fix, `k8s/minotaur-lb.yaml` AVD-KSV-0108. That last check flags any ExternalName Service; this one names the in-cluster ingress controller, not an outside address |
| After a WSL or Docker Desktop restart | Minikube must be started again by hand. See [OPERATIONS.md](OPERATIONS.md) |

## Still open

- **PENDING APPROVAL:** drift experiment; `SRS.md` reconciliation;
  frontend base-image update; A13 (`.wslconfig`, optional).
- **PENDING USER ACTION:** A12 Telegram credentials (optional).
- **NOT RUN:** `site.yml` on a fresh machine.

## Human-only

H1 playtest, H2 three cross-explain sessions, H3 two clean rehearsals, H4
the recorded demo, H5 commits by every member, H6 pipeline screenshots. All
are **HUMAN TASK**: not done, and not marked done here.
