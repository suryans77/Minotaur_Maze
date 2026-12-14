# Phase 6 gate review: harden and rehearse

**Project status (2026-12-14): IMPLEMENTATION COMPLETE, DEPLOYMENT
VERIFIED.** App build #20 (`ea00a2f`) is live with `model-p4c-r2`. The
remaining obligations are the human tasks H1–H3 and H6 and the open SRS
decisions ([CHECKLIST.md](CHECKLIST.md)).

Checked on **2026-12-11**, with live results added on 2026-12-14. The game
and the model are frozen. Phase 6 here covers documentation, a clean
rebuild, notifications, the drift experiment's preparation, a dashboard
review and the demo preparation. The human parts (playtest, cross-explain,
rehearsals, screenshots) cannot be done by an automated review. They are
procedures in [HUMAN_TASKS.md](HUMAN_TASKS.md), and are reported as
**HUMAN TASK** below, not as done. The project owner has decided that the
demo video (H4) is not required. They report commits by every member (H5)
as complete; this review did not check that.

## Exit gate ([BUILD_PLAN.md](BUILD_PLAN.md), Phase 6)

| Gate item | Status | Evidence |
|---|---|---|
| Every row of the SRS traceability matrix shown live at least once | **HUMAN TASK** | [TRACEABILITY.md](TRACEABILITY.md) maps every requirement to code, tests, evidence and a demo method. Every automated gate behind those rows ran live on 2026-12-11 and 2026-12-14 (Phase 4 and 5 gate documents). Showing each row to the assessors happens in the rehearsals and the demo |
| Two full rehearsals end to end without a manual fix | **HUMAN TASK** | Procedure H3 |
| Each person has explained the full architecture without notes | **HUMAN TASK** | Procedure H2 |
| A 3-minute recorded demo video exists | **NOT REQUIRED** (owner's decision, 2026-12-14) | Script kept in [DEMO.md](DEMO.md); procedure H4 |

## Phase 6 tasks

| Task (Build Plan) | Status | Evidence |
|---|---|---|
| Second classmate playtest | **HUMAN TASK** | Procedure H1 |
| Final balance pass | **Not applicable** | The game balance is frozen by instruction. No setting was changed |
| README, including the Ansible Vault justification | **DONE** | `README.md` (rewritten), with the equivalent-tools paragraph |
| Full rebuild from a clean machine state | **PASS** (isolated rebuild); **PASS** (`site.yml` dry run on the live machine); `site.yml` on a fresh machine **NOT RUN** | `ops/clean-rebuild.sh` on 2026-12-11, and `site.yml --check` on 2026-12-14. Details below |
| Build notifications | **PASS** (log + archive); Telegram **PENDING USER ACTION** (A12, optional) | `ci/notify.sh`, called from both Jenkinsfiles' `post`. Its output is in every console from app build 11 and model build 1 on |
| Screenshot of every pipeline stage | **HUMAN TASK**, deferred to the report by the owner | Procedure H6; both jobs have real builds to capture |
| Retrain on a held-back bot style (drift story) | **DEFERRED** (it trains a separate model; not run) | `ops/drift/prepare.sh`, details below |
| Remaining technical failures and security findings | **DONE** where infrastructure could fix them (2026-12-14) | Details below |
| Final dashboard polish | **DONE** (review); no change needed | Details below |
| Innovation and MLOps talking points | **DONE** | [DEMO.md](DEMO.md) explanations and viva Q&A |

### Technical fixes (2026-12-14)

Infrastructure only. The 226 frozen files and `model.txt` (`fa5c9d9d…`) are
unchanged.

| Item | Result | Where |
|---|---|---|
| NFR-04 over the whole load run | +44 % FAIL → **PASS** at +13.9 % and +16.3 % (two 1,800-game runs). metrics-server every 15 s, HPA +8 pods per step, verdict from Elasticsearch | [PHASE5_GATE.md](PHASE5_GATE.md#load-balancing) |
| One pod at 40 games | p95 162.7 ms at 0.5 CPU → **5.4 ms** at the new 1000m limit | [PHASE5_GATE.md](PHASE5_GATE.md#single-pod-latency) |
| Frontend CVEs | 3 CRITICAL, 77 HIGH → **0 CRITICAL, 3 HIGH** on `nginx:1.30-alpine`. The 3 HIGH wait for an upstream BusyBox rebuild | [PHASE5_GATE.md](PHASE5_GATE.md#image-scanning-nfr-08-srs-62-step-9) |
| AVD-KSV-0108 | **Gone**: no ExternalName Service; the game calls the ingress controller by its DNS name | `k8s/minotaur-decide.yaml` |
| Nightly training | Failed every night at Train → **suspended**. Kept suspended by the owner's decision; FR-M-14's 02:00 run is not met (R12) | `Jenkinsfile.model` |
| SRS | Documentation corrections only; requirement changes still need decisions | [SRS_RECONCILIATION.md](SRS_RECONCILIATION.md) |

### Clean rebuild (2026-12-11)

`ops/clean-rebuild.sh` started from a copy of the working tree with nothing
ignored: 331 files from `7def85f` plus the uncommitted changes. The copy had
no `.env`, no model files, no caches and no virtualenvs. Results:

| Step | Result |
|---|---|
| Test stages (pytest + ruff in each image): mazecore, game, minotaur, frontend, simbots, model | 6/6 PASS |
| Runtime images (compose build) and trainer image | PASS |
| `kubectl kustomize k8s` | PASS, 15 objects |
| `ansible-playbook --syntax-check`: deploy-model, deploy, elk, site | 4/4 PASS |
| Isolated compose stack (project `mm-clean`, `127.0.0.1:18090`) | All three services healthy; `/api/info` → `{"build":"clean","model_version":"rule-based"}` |
| 4 bot games through the stack (`--require-complete`) | 4/4 complete |
| Cleanup | Stack, network and images removed |

The running app, Minikube and ELK were not touched. Without the ignored model
files the clean minotaur image is rule-based, as on a fresh clone. The
pipelines supply the model.

`site.yml` against a *fresh machine* has not been run, because there was
no spare machine. On 2026-12-14 it ran on the live machine in check mode
with the vault (approval A14, `ops/out/a14-20261214T105658Z`). The result
was `ok=51 changed=0 failed=0`, with tasks from all seven roles.

The first attempt stopped at the `docker` role. Check mode skips `command`,
`uri` and `wait_for` tasks, so the asserts had nothing to read. Commit
`e73918e` marks the 24 read-only tasks `check_mode: false`; every write is
still skipped under `--check`. The Jenkins and ngrok parts are opt-in.

### Build notifications (SRS 6.2 step 13)

`ci/notify.sh <result> <summary-file>` always prints the notification and
writes `notification.json`, which the pipelines archive. The summary carries:

- the app pipeline's result and build;
- the model pipeline's mode, tag and every verdict line, i.e. which gate
  refused a model and its measured value.

The script sends to Telegram only when both optional Jenkins credentials
exist. The token goes to `curl` on stdin, never on the command line, and the
script always exits 0: a notification never changes a build result. Nothing
is sent externally today.

App build 10 showed a bug in the `post` block: `ls trivy/*.json && echo`
returned 2 when the scan had not run, and that failed the `post` step. Commit
`0d4fd83` wraps it in an `if`, and app build 11 confirmed the notification
runs after an early failure.

### Drift experiment (prepared, not run; deferred by the owner)

`ops/drift/prepare.sh` produced
`ops/out/drift-20261211T141143Z/`. The three configs were validated by the
trainer's own validator:

| File | Purpose |
|---|---|
| `train-exit_rusher.yaml` | The "before" model: `model/config.yaml` with the purposeful styles reduced to `[exit_rusher]` |
| `eval-backtracker.yaml`, `eval-exit_rusher.yaml` | Single-style evaluation sets on seeds past every committed range |
| `*.diff` | Each one against `model/config.yaml` |
| `PLAN.md` | The exact commands |

Step 2 of the plan trains one unpublished model. It runs only with explicit
approval, in that directory. `model/`, `minotaur/model/` and the production
model are only ever read. The expected story (accuracy on backtracker falls
for the exit-rusher-only model and recovers with `model-p4c-r2`) is a
hypothesis until measured.

### Dashboard review

| Check | Result |
|---|---|
| Saved objects | 42 in 6 files: 4 dashboards, 28 visualisations, 5 data views, 5 searches |
| Duplicate IDs | None |
| Same title under different IDs | None |
| Import | `elk/kibana/import.sh` uses `_import?overwrite=true`: idempotent by ID |
| Generator in sync | `elk/test` (27 tests) checks the committed objects equal `build_saved_objects.py`'s output |
| Fields | Panels read Appendix B fields (`model_version`, `reason` on `fallback` events, `latency_ms`, Kubernetes pod metadata) |
| Gaps | No CPU or memory panel. These are not in Elasticsearch, since there is no Metricbeat; `kubectl top` covers them. The gameplay heatmap draws the Phase 4c walls; catches recorded on the old maze plot over them unless filtered by date (Phase 4c decision 1) |

No saved object was changed. They were imported under approval A9 on
2026-12-11 (`ansible/elk.yml`, `changed=0` on re-run). `check_kibana` then
found 42 objects in Git, 42 exported from Kibana and 4 dashboards: Kibana
matches Git (`ops/out/elk-20261211T164827Z`).
