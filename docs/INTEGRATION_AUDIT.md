# Integration audit (2026-12-11)

This is the starting point of the Phase 4 integration and Phase 5/6 work. It
records:

- what the latest gameplay commit contains;
- the frozen baseline;
- the gaps found before any infrastructure change.

The final audit (end of the work) is in the completion report. It repeats
the same checks.

## 1. Inspection of the latest gameplay changes (`7def85f`)

`7def85f` ("Phase 4: ML Minotaur, model pipeline, new layout and path
prediction") is on `main` and `origin/main`. Against `70979c7` (Phase 3,
which the cluster still runs) it changes the game as follows. The detail is
in [PHASE4_GATE.md](PHASE4_GATE.md) Phases 4b/4c.

| Area | Change | Where |
|---|---|---|
| Level | New 25×25 braid maze (seed 2238, braid 15.70 %); exits `[1,3]`, `[21,1]`, `[17,23]`; 12 start cells, each with one furthest exit, 4/4/4 | `levels/maze.json`, `mazecore/maze.py`, `mazecore/tools/generate_maze.py` |
| Active exit | `furthest` from the player's start, instead of random | `config/game.yaml` `game.active_exit` |
| Speeds | Player 0.81, Minotaur 0.8. The loader refuses a player that is not faster | `config/game.yaml`, `mazecore/settings.py` |
| Hearing | Radius 15 along corridors (`through_walls: false`) | `config/game.yaml`, `mazecore/perception.py` |
| Minotaur start | Within 6 cells of the maze centre, ≥ 15 moves from the player | `config/game.yaml` `start_radius`, `mazecore/spawn.py` |
| ML hunting | Exit prediction plus path prediction: from possible starts before the first sighting, then meeting the player on the predicted path | `mazecore/intercept.py`, `mazecore/track.py` |
| Escape reveal | The `end` message carries the Minotaur's cell after an escape; the browser draws it behind the result | `game/app/session.py`, `frontend/site/game.js` |
| Model | `model-p4c-r2`: LightGBM, 27 features, trained on simulated games (build `p4c-r2`, commit `uncommitted`, config hash `711383d1d5237b96`). `minotaur/model/` (ignored); an unchanged, checksummed copy is committed in `model/approved/model-p4c-r2/` (`2739263`) for the promote run | `features/`, `model/`, `minotaur/` |
| Timing | 10 ticks/s, 45 s limit, memory 5 s: unchanged | `config/game.yaml` |

**All subsequent infrastructure and documentation describe this
implementation.** In particular:

- the fun check and the gates are measured under these rules;
- the gameplay `config_hash` differs from build 8's, which drives the
  deploy order in [APPROVALS.md](APPROVALS.md);
- the escape reveal and path prediction appear in the demo explanations.

## 2. Frozen baseline

**Frozen files.** 226 files were hashed with SHA-256 before any change:

- every tracked file under `game/`, `mazecore/`, `minotaur/`, `features/`,
  `model/`, `simbots/`, `frontend/`, `config/`, `levels/` and `datasets/`;
- the ignored model artifacts `minotaur/model/model.txt` and `metadata.json`;
- everything under `model/artifacts/`.

The final audit compares the same set.

**Baseline tests** (local, before any change):

| Suite | pytest | ruff check | ruff format |
|---|---|---|---|
| mazecore | 365 passed | clean | 30 files formatted |
| features | 15 passed | clean | 9 |
| game | 157 passed | clean | 22 |
| minotaur | 28 passed | clean | 5 |
| simbots | 48 passed | clean | 11 |
| model | 60 passed, 1 skipped | clean | 21 |
| elk (`unittest`) | 27 passed | | |

## 3. Initial audit: gaps found

| # | Gap | Effect | Resolution |
|---|---|---|---|
| 1 | No `minotaur-model` Jenkins job | G1/G2 cannot run in Jenkins | Job definition prepared (`jenkins` role, `jenkins_manage_jobs`). Creating it needs approval (A2) |
| 2 | The model pipeline trains from the Phase 3 Elasticsearch runs, which `train` refuses under today's rules | No model can reach the cluster through the pipeline | `MODE=promote` for the approved model; `DATA_SOURCE=simulate` for train mode. The 02:00 schedule was suspended on 2026-12-14 (`621d84d`): every nightly run failed at Train; it stays suspended by the owner's decision (SRS_RECONCILIATION R12) |
| 3 | The app pipeline's fun check runs against the rule-based production (28 %) | The app pipeline cannot deploy the Phase 4c game first | Deploy order: promote, then app (APPROVALS) |
| 4 | The cluster runs build 8 (Phase 3), with 1 replica each, and no HPA or PDB | FR-D-10/12 not met live | Manifests written (A4) |
| 5 | Last app run #9 failed at "Production model": the Minikube API was down at the time | — | Minikube is up now. Re-run (A4) |
| 6 | No `secrets` or `jenkins` roles; no vault | FR-D-07, FR-D-09, FR-D-20 to 22 | Implemented; the vault needs your password (A11) |
| 7 | No Trivy stage; no notification | SRS 6.2 steps 9 and 13 | `ci/trivy-scan.sh` (report only), `ci/notify.sh` |
| 8 | No load, zero-downtime, rollback or fallback-on-cluster tooling | Phase 5 gate | `ops/` scripts, cluster-changing ones behind `CONFIRM=yes` |
| 9 | ELK stopped; WSL VM 7.4 GiB < SRS budget | NFR-12; dashboards not live | Resource analysis (PHASE5_GATE); A9 done: ELK up and dashboards live. A13 optional: everything, ELK included, ran within 7.4 GiB on 2026-12-14 (R17) |
| 10 | The ngrok unit differs from SRS Appendix C | FR-D-03 wording | Verified by the `jenkins` role; reconciliation R18 |
| 11 | Frontend base image (Alpine 3.21.3, end of support) has 3 critical CVEs | NFR-08: report only | Resolved 2026-12-14 (`a0bea20`): the pipeline passes `NGINX_IMAGE=nginx:1.30-alpine` (Alpine 3.24.4). `frontend:18`: 0 critical, 3 high (busybox, fix not yet in the base image) |

No frozen file needed changing for any of these. No gameplay or ML blocker
was found that required approval.
