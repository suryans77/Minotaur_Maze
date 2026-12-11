# Phase 6 gate review: harden and rehearse

Checked on **2026-12-11**. The game and the model are frozen. Phase 6 here
covers documentation, a clean rebuild, notifications, the drift experiment's
preparation, a dashboard review and the demo preparation. The human parts
(playtest, cross-explain, rehearsals, video) are procedures only:
[HUMAN_TASKS.md](HUMAN_TASKS.md).

## Exit gate ([BUILD_PLAN.md](BUILD_PLAN.md), Phase 6)

| Gate item | Status | Evidence |
|---|---|---|
| Every row of the SRS traceability matrix shown live at least once | **NOT DONE** | [TRACEABILITY.md](TRACEABILITY.md) maps every requirement to code, tests, evidence and a demo method. Live showing needs the approvals and the rehearsals |
| Two full rehearsals end to end without a manual fix | **NOT DONE** (human) | Procedure H3 |
| Each person has explained the full architecture without notes | **NOT DONE** (human) | Procedure H2 |
| A 3-minute recorded demo video exists | **NOT DONE** (human) | Script in [DEMO.md](DEMO.md); procedure H4 |

## Phase 6 tasks

| Task (Build Plan) | Status | Evidence |
|---|---|---|
| Second classmate playtest | **NOT DONE** (human) | Procedure H1 |
| Final balance pass | **Not applicable** | The game balance is frozen by instruction. No setting was changed |
| README, including the Ansible Vault justification | **DONE** | `README.md` (rewritten), with the equivalent-tools paragraph |
| Full rebuild from a clean machine state | **DONE (isolated)**; `site.yml` on a fresh machine **PENDING** | `ops/clean-rebuild.sh` on 2026-12-11, details below |
| Build notifications | **DONE** (log + archive); Telegram **PENDING** credentials (A12) | `ci/notify.sh`, called from both Jenkinsfiles' `post` |
| Screenshot of every pipeline stage | **NOT DONE** (human, after A3/A4) | Procedure H6 |
| Retrain on a held-back bot style (drift story) | **PREPARED; NOT RUN** (training needs approval) | `ops/drift/prepare.sh`, details below |
| Final dashboard polish | **DONE** (review); no change needed | Details below |
| Innovation and MLOps talking points | **DONE** | [DEMO.md](DEMO.md) explanations and viva Q&A |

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

`site.yml` against a *fresh machine* has not been run. There was no spare
machine, and running it here would act on the live demo machine. Its roles
verify before they change anything, and the Jenkins and ngrok parts are
opt-in.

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

### Drift experiment (prepared, not run)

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
| Saved objects | 49 in 6 files: 4 dashboards, 28 visualisations, 5 data views, 5 searches |
| Duplicate IDs | None |
| Same title under different IDs | None |
| Import | `elk/kibana/import.sh` uses `_import?overwrite=true`: idempotent by ID |
| Generator in sync | `elk/test` (27 tests) checks the committed objects equal `build_saved_objects.py`'s output |
| Fields | Panels read Appendix B fields (`model_version`, `reason` on `fallback` events, `latency_ms`, Kubernetes pod metadata) |
| Gaps | No CPU or memory panel. These are not in Elasticsearch, since there is no Metricbeat; `kubectl top` covers them. The gameplay heatmap draws the Phase 4c walls; catches recorded on the old maze plot over them unless filtered by date (Phase 4c decision 1) |

No saved object was changed or applied. Import is approval A9.
