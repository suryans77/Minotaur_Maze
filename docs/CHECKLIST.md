# Project checklist (live)

Updated **2026-12-11**. Every row says what evidence exists. A gate counts as
passed only with a runtime result; an implementation or a dry run is not
enough.

- The `A` numbers are approvals: [APPROVALS.md](APPROVALS.md).
- The `H` numbers are human tasks: [HUMAN_TASKS.md](HUMAN_TASKS.md).
- The local evidence logs are git-ignored, in
  `ops/out/phase4-integration-20261211/` and `ops/out/clean-rebuild-*`.

## Gate map

| Gate | Status | Evidence now | Needs |
|---|---|---|---|
| **P4 G1**: model deployed by Jenkins; version in the UI and Kibana | Approval required | The promote mode in `Jenkinsfile.model` passes Jenkins' validator. Its full verdict, run locally, gives PASS (exit 0). The approved model is committed (`2739263`, `model.txt` `fa5c9d9d…`). The job config is rendered (`ops/out/a2/`). `ops/verify-model.sh` checks the image tag, the in-pod model checksum, `/health`, `/api/info`, `config_mismatch` and Kibana; today it correctly reports FAIL on rule-based build 8 | A1c → A2 → A3 → A4, then A9 for Kibana |
| **P4 G2**: a build blocked by a gate, in Jenkins | Approval required | Phase 4 local verdict blocked the dev model | A1, A2, A10 |
| **P4 G3**: fun 40–60 % | Completed and verified (local) | 56.67 % (34/60) on the scratch copy; 56.7 % in 1,000 games (Phase 4c) | It is re-measured in Jenkins by A3 |
| **P4 G4**: quality beats the baseline | Completed and verified (local) | 0.4569 vs 0.0192; 10/10 checkpoints above 33.3 % | Re-measured by A3 |
| **P4 G5**: ML beats rule-based | Completed and verified (Phase 4c record) | 56.7 % vs 28.0 % in 1,000 games (`docs/phase4c/ablation-1000.json`) | Nothing |
| **P4 G6**: fallback | Compose: verified (Phase 4). Minikube: approval required | `ops/fallback-test.sh` | A4, A8 |
| **P4 latency**: p95 < 20 ms | Partial | One pod, 8 games: p95 2.81 ms PASS. One pod, 40 games: p95 128.57 ms **FAIL**, so the result depends on autoscaling | A5 on the cluster |
| **P5**: scales to ≥ 6 pods, p95 < 20 ms | Approval required | HPA (2–10 at 35 %) passes a server-side dry run | A4, A5 |
| **P5**: requests spread within ±20 % | Approval required; **expected to FAIL as deployed** | Analyzer (10 tests). Offline, with the game's unchanged client: per connection (kube-proxy) up to 291 % deviation; per request (ingress-nginx) ≤ 0.1 % (`ops/out/nfr04-sim-20261211/`). Infrastructure-only fix prepared and dry-run: `ops/nfr04/decide-via-ingress.patch` | A5, then A5b if it fails |
| **P5**: zero dropped games during a deploy | Approval required | `ops/zero-downtime-test.sh` | A4, A6 |
| **P5**: rollback in one command | Approval required | `ops/rollback.sh` | A3/A4, then A7 |
| **P5**: no plaintext secrets; Vault | gitleaks and leak check: verified. Vault: tested with dummy values only | `ops/leak-check.sh --jenkins 10` finds 0 hits for the 6 secrets | A11 (your password file) |
| **P5**: seven Ansible roles from a short `site.yml` | Static: verified. Runtime: approval required | Syntax 4/4. Lint is clean on the new roles; 16 findings in the untouched roles. Check mode verified read-only module by module (APPROVALS A14) | A14 (check mode) |
| **P6**: docs, diagrams, traceability, reconciliation, demo pack | Completed (written and cross-checked) | `docs/` | Team review; `SRS.md` changes need your approval |
| **P6**: clean-machine rebuild | Completed and verified (isolated stack, port 18090) | `ops/out/clean-rebuild-*` | A real fresh machine: human |
| **P6**: notifications | Implemented: build log and archived file. Telegram is optional | `ci/notify.sh` | A12 (optional) |
| **P6**: drift experiment | Prepared, not run (it trains a separate model) | `ops/out/drift-20261211T141143Z/PLAN.md` | Explicit approval to train |
| **P6**: playtest, cross-explain, rehearsals, video, screenshots, commits by all | Human-only, pending | Procedures and evidence templates | H1–H6 |

## Completed and verified

- Test suites match the baseline:
  - mazecore 365, features 15, game 157, minotaur 28;
  - simbots 48, model 60 + 1 skipped, ELK 27;
  - ops 10.
- Ruff is clean, and shellcheck is clean on every new script.
- The 226 frozen gameplay and ML files are byte-identical to the baseline
  (`frozen_baseline.sha256`).
- All three Jenkinsfiles pass Jenkins' own validator.
- kustomize renders 15 objects, and the server-side dry run exits 0. With
  the NFR-04 patch: 17 objects, and the dry run passes, including the
  ingress-nginx admission webhook.
- The seven local commits `a0bb8bf`..`2739263` were verified: staged sets
  exact, scripts 100755, no vault, no attribution, frozen files untouched.
- `minotaur-model` job XML rendered from the role template. Its parameters
  equal `Jenkinsfile.model`'s, and its SCM block equals the live
  `minotaur-maze` job's.
- The nightly `MODE=train` cannot produce a model: the trainer refuses data
  recorded under other rules before fitting.
- `ops/stage-approved-model.sh` was tested in a throwaway copy. Its output
  is byte-identical to the source, it re-runs idempotently, and
  `sha256sum --check` passes.
- Vault: encrypt and decrypt round trip, and the script's refusals, all with
  dummy values.
- gitleaks finds nothing in the history, the tree or the model file.
  `ops/leak-check.sh` finds 0 hits in the tree, history, `ops/out/` and
  Jenkins logs (`minotaur-maze` #1–#9, `minotaur-datagen` #1).
- Trivy findings are documented, report-only, and all pre-existing.

## Implemented, not runtime-tested

- `Jenkinsfile`: Trivy stage and notifications.
- `Jenkinsfile.model`: promote mode, Service verification and the
  `config_hash` comparison.
- HPA, PDBs, the minotaur `startupProbe` and `preStop`, and the 2-replica
  game and frontend.
- `ops/load-test.sh`, `ops/zero-downtime-test.sh`, `ops/rollback.sh` and
  `ops/fallback-test.sh` against the cluster.
- The `secrets` and `jenkins` roles against live Jenkins and Kubernetes.
- Kibana import of the model dashboard showing `model-p4c-r2`.

## Failed or known-broken (reported, not hidden)

| Item | State |
|---|---|
| One pod serving 40 games | p95 128.57 ms (by design, this needs the HPA) |
| Jenkins `minotaur-maze` #9 | FAILURE: the Minikube API was unreachable then; the API is up now |
| `minotaur-logstash` container | Last start (2026-12-06) failed on a stale Docker Desktop bind mount. A9 recreates the containers (`--force-recreate`); data volume kept |
| Nightly `MODE=train` from Elasticsearch | Fails at Train: the recorded datasets are Phase 3 rules. A team decision (SRS_RECONCILIATION R12) |
| Frontend image | 3 CRITICAL CVEs from its Alpine 3.21.3 base image, which is past end of life. Pre-existing; the fix is a base-image update, your decision |
| ansible-lint | 16 findings in `common` and `k8s_cluster` (untouched, pre-existing) |

## Approval required (in order)

A1a / A1b: **done**. A13 (optional, first) → A11 steps 1–4 → A1c → A2 → A3 →
A4 → A9 → A5 → (A5b if NFR-04 fails) → A6 → A7 → A8 → A10 → A11 step 5 → A14
→ A12 (optional).

## Human-only

H1 playtest, H2 three cross-explain sessions, H3 two clean rehearsals, H4
the recorded demo, H5 commits by every member, H6 pipeline screenshots. All
are pending.
