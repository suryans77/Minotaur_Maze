# Phase 3 gate review

Status of the Phase 3 ("Data and dashboards") exit gate in
[`BUILD_PLAN.md`](BUILD_PLAN.md). Checked on **2026-12-06** on the demo machine
(WSL2 Ubuntu, Minikube on Docker Desktop, ELK 8.19.26 on Docker Compose, basic
licence). Working tree on top of commit `87eb0b4`, not yet committed.

**The four Build Plan gate items pass, and the Jenkins changes have run in
Jenkins** (app build #8, dataset job build #1). The one item left is the
accuracy alert, which needs Phase 4's gate score. See [Open items](#open-items).

## Exit gate

| # | Gate item | Status | Evidence |
|---|---|---|---|
| G1 | At least 300 purposeful bot games stored, tagged `source: bot` with `bot_style` | **PASS** | Run `p3-purposeful`: 320 games, 320 valid. An independent Elasticsearch query finds 160 `exit_rusher` and 160 `backtracker` games with a `game_end`, `source: bot`. See [Dataset](#dataset) |
| G2 | Aimless-bot games stored and clearly separable by query | **PASS** | Run `p3-aimless`: 320 games, 320 valid (160 `right_turner`, 160 `random_walker`). The training query selects 324 purposeful games and **0** aimless or excluded games |
| G3 | Three dashboards load from saved objects in Git | **PASS** | `elk/kibana/*.ndjson` imported by the `elk` Ansible role; `check_kibana.py`: 35 objects in Git, 35 exported from Kibana, identical, one copy of each dashboard. Screenshots in [`phase3/`](phase3/) |
| G4 | The catch heatmap shows a visible pattern rather than uniform noise | **PASS** | Aimless catches: 253 over 73 of the 303 floor cells, with 42 % in five central cells. Purposeful catches: 34 over 20 cells, 53 % in five top-left cells near exit 0. See [Heatmap](#heatmap) |

## Phase 3 work items

| Item | Status | Evidence |
|---|---|---|
| Headless bot runner with sped-up ticks, same game semantics | **PASS** | `GAME_TIME_SCALE` (game server) changes only wall-clock time; `game/test/test_time_scale.py` plays identical games at 1× and 4× and gets identical events. Real runs: median speed-up 3.98–4.0×, **0** late inputs in 648 games |
| Configurable counts, styles, concurrency, seeds; batches; resume without duplicates | **PASS** | `simbots/simbots/datagen.py` and `dataset.py`; 35 new simbots tests (48 in all, up from 13). Batches of 40, concurrency 3, Elasticsearch back-pressure checks |
| Every game validated; run fails on incomplete or invalid games | **PASS** | `verify`: 648/648 valid across three runs, 0 incomplete |
| Dataset manifest | **PASS** | `datasets/runs/p3-{pilot,purposeful,aimless}.json` |
| Phase 2 probe games excluded, nothing deleted | **PASS** | `datasets/exclusions.json`, six games; all still in Elasticsearch, unchanged |
| Index per event family, mappings, 30-day ILM attached | **PASS** | Templates for `minotaur-{game,ai,pipeline}-*` and `minotaur-alerts`; all 9 existing indices green and managed by `minotaur-30d` |
| Idempotent ingestion | **PASS** | Logstash gives each document a SHA-256 content id; the same line shipped twice is one document |
| Gameplay, Platform, Delivery dashboards | **PASS**, with panels marked unavailable where no data exists | See [Dashboards](#dashboards) |
| Ansible `elk` role, idempotent | **PASS** | `ansible/elk.yml` and in `site.yml`; re-runs `changed=0`; saved-object import 6/6 after the fix below |
| Alerts (SRS 8.3) on basic-licence features | **PASS** for two rules, **PENDING** for one | Latency and error-rate rules run every minute, outcome `succeeded`. Accuracy rule: Phase 4. See [Alerts](#alerts) |
| Reversible theme change, prepared for a demo push | **PASS** (not switched on) | See [Theme change](#theme-change) |
| Jenkins: existing stages kept; ELK check stage; `pipeline_run`; separate dataset job | **PASS** | App build #8 (push of `70979c7`): SUCCESS, Check ELK config 20/20, first `pipeline_run` recorded. `minotaur-datagen` #1: SUCCESS. See [Jenkins](#jenkins) |
| Tests, lint, Docker test stages, kustomize | **PASS** | See [Verification](#verification) |

## Dataset

Generated against `game-datagen` (`k8s/datagen.yaml`): the game image
`suryans77/game:p3dev`, built locally from this working tree, with
`GAME_TIME_SCALE=4`, deciding through the deployed `minotaur:7` (rule-based).
The bots ran in a container on Minikube's Docker network, one hop from the
NodePort. The human-playable `game`, `minotaur` and `frontend` pods were not
touched and kept running build 7 throughout.

| Run | Styles | Seeds | Attempted | Valid | Events | Result |
|---|---|---|---|---|---|---|
| `p3-pilot` | all four, 2 each | 9000–9007 | 8 | 8 | 2,635 | |
| `p3-purposeful` | exit_rusher, backtracker | 10000–10319 | 320 | 320 | 36,937 | exit_rusher 135 escaped / 25 caught (15.6 %); backtracker 149 / 9 / 2 timeouts (5.6 %) |
| `p3-aimless` | right_turner, random_walker | 20000–20319 | 320 | 320 | 114,349 | right_turner 0 / 134 / 26 (83.8 %); random_walker 14 / 119 / 27 (74.4 %) |

Events per family, from Elasticsearch: purposeful 17,175 game and 19,762 ai;
aimless 55,894 game and 58,455 ai. By type for the purposeful run:
`game_start` 320, `game_end` 320, `step` 16,535, `minotaur_decision` 16,535,
`prediction_outcome` 3,200, `fallback` 27 (0.16 % of decisions).

**Training set.** `python -m simbots.datagen query --runs p3-pilot,p3-purposeful,p3-aimless`
gives a query for `source: bot`, purposeful styles, validated ids, minus
exclusions. Run against Elasticsearch it returns 324 games (162 per purposeful
style) and 37,361 events; 0 aimless games and 0 excluded games match.

**Validation** checks, per game: one `game_start` and one terminal
`game_end` with the same `game_id`; `source: bot` and the right `bot_style` on
every event; no duplicate documents; ticks 1…T contiguous; `duration_s` = T/10;
a legal path; an ending consistent with the path; ten `prediction_outcome`
events; not excluded; no late inputs.

**Exclusions** (`datasets/exclusions.json`, events kept as they are):
drain-probe games `74548681…`, `935084bd…`, `9f08e1ac…`; win-probe
`10b3be7c…`; field-check `698f0ecd4f1649d39934e6390fe56352` (labelled
random_walker, no bot played it); `elk-test-001` (Phase 1 pipeline test).

Phase 2 documents indexed before content ids existed may contain duplicates
(all-time `game_end` count 176 against 175 distinct `backtracker` games). The
validator flags duplicates, and the training query allow-lists only the
validated Phase 3 games, so they cannot reach a dataset.

## Elasticsearch

- ILM policy `minotaur-30d`: hot, then delete at 30 days. Age is taken from the
  date in a daily index's name (`index.lifecycle.parse_origination_date`).
- Component templates `minotaur-settings` (1 shard, 0 replicas, the policy) and
  `minotaur-events-mappings` (50 fields, string shapes as before, so the data
  views see no conflicts). Index templates for the three event families and
  `minotaur-alerts`.
- The role attached the policy to the 9 indices that predate it and only added
  mappings. `GET minotaur-*/_ilm/explain`: all 9 `minotaur-30d`, phase `hot`;
  `_cat/indices`: all green.

## Dashboards

Screenshots (headless Chrome against the live Kibana):
[gameplay](phase3/dashboard-gameplay.png),
[platform](phase3/dashboard-platform.png),
[delivery](phase3/dashboard-delivery.png).
Every time chart carries deploy markers from `app_deployed`.

| Dashboard | Panels | Data |
|---|---|---|
| Gameplay | Games per minute (humans / purposeful / aimless); win-loss share by player; escape-time distribution; catch heatmap over the maze for all games, purposeful and aimless; active exit vs exit used. Controls: source, bot style, build | Measured |
| Platform | Requests per pod; Minotaur latency p50/p95 with the 20 ms target; p95 by pod; active games per game pod; pods writing events by Deployment; errors by service and HTTP 5xx; fallbacks by reason; requests per pod (total); alert documents. Controls: build, service | Measured: p50 ≈ 0.45 ms, p95 ≈ 0.9 ms. **Unavailable:** CPU, memory and HPA replica counts (no metrics collected until Phase 5); stated on the dashboard |
| Delivery | Deployments by image; builds deployed; pipeline runs by result; game activity with deploy markers; deployments search; model training search | Measured: builds 5 and 7. **Empty until it exists:** `pipeline_run` (first Jenkins run of this Jenkinsfile) and model gates (`model_trained`, Phase 4). Nothing is simulated |

### Heatmap

The maze is fixed and only start cells vary, so the heatmap shows where the
rule-based Minotaur actually catches players. Aimless bots are caught in the
central corridors, cells (11–13, 11–13). Purposeful bots are caught rarely,
mostly near the top-left exit, at (1–3, 3–5). The two panels are clearly
different, and neither looks uniform.

## Saved objects and Ansible

`elk/kibana/build_saved_objects.py` generates the five NDJSON files (5 data
views, 5 saved searches, 22 visualizations, 3 dashboards, all with fixed ids);
`--check` fails if a file is out of date. The `elk` role imports them in
dependency order with `overwrite=true`, so re-imports update in place.

**Fixed during verification:** the role's import intermittently failed with
HTTP 400 "Bad control character in string literal" on the 94 KB gameplay
file. Ansible sends file parts base64-encoded by default; the role now sends
them unencoded (`multipart_encoding: 7or8bit`), and a test checks the files
are ASCII. After the fix: 6/6 consecutive imports passed and the full role
reports `ok=23 changed=0 failed=0`.

## Alerts

Kibana 8.19.26, basic licence: only the `.index` and `.server-log` connectors
are enabled, so each rule writes to the `minotaur-alerts` index and the
Kibana log (`elk/kibana/alerts/`, applied by the `elk` role).

| Rule | Status |
|---|---|
| Minotaur p95 latency above 20 ms for 5 minutes (ES|QL on `minotaur_decision.latency_ms`) | **Active**, runs every minute, last outcome `succeeded`, 0 alerts. Live p95 is about 0.9 ms |
| Error or fallback events above 1 % of requests for 5 minutes | **Active**, same. The rule's query, run over the 2026-12-05 16:30 window of the Phase 2 Minotaur outage, gives 961 of 2,429 (39.56 %), so it would have fired; no alert document was written for this check |
| Accuracy more than 10 points below the deployed model's gate score | **PENDING (Phase 4).** There is no gate score until the model pipeline writes `model_trained`. Not created, and nothing stands in for it |

Not tested end to end: no rule has fired, so no document has been written to
`minotaur-alerts` yet. The Phase 5 load test is the natural first real trigger.

## Theme change

A "bronze" page theme in `frontend/site/style.css`: warm colours, a bronze
header rule and button. The maze canvas and the game are unchanged. It is
**off**. The demo push switches it on with one line in
`frontend/site/index.html`:

```html
<html lang="en" data-theme="bronze">
```

Reverting means removing the attribute. `frontend/test/theme.test.mjs` checks
that both themes pass WCAG AA contrast in light and dark mode, and that
`index.html` only selects a theme that exists. Those tests pass with the theme
on and with it off. Before/after: [default](phase3/theme-default.png),
[bronze](phase3/theme-bronze.png).

## Jenkins

- `Jenkinsfile`: every existing stage is unchanged. Added a **Check ELK
  config** stage (in the parallel Verify block, `python:3.11-slim`, read-only
  mount, 20 tests). Added a `post { always }` step that posts one
  `pipeline_run` event (job, result, duration, commit, build) to Logstash; it
  is best effort and never changes the build result.
- `Jenkinsfile.datagen`: a new, separate, manually started job with no
  triggers. It checks its parameters, scales `game-datagen` to 1, builds the
  datagen image, plays and verifies the run, and archives the manifest. It
  always scales back to 0.
- **App build #8**, started by the GitHub push of `70979c7`: SUCCESS in
  126.5 s. Check ELK config ran 20 tests, OK. The deploy moved all three
  services to `:8` and re-pinned `game-datagen` to `suryans77/game:8`, still
  at `replicas: 0`. The `post` step wrote the first `pipeline_run` (build 8,
  SUCCESS), which now shows on the Delivery dashboard.
- **Job `minotaur-datagen`** (Pipeline from SCM, same repository and branch as
  `minotaur-maze`, Script Path `Jenkinsfile.datagen`, no triggers). Credential
  `elastic-password` (Secret text, global). **Build #1**, started by hand with
  run id `p3-jenkins-smoke` and 2 games per purposeful style: SUCCESS in 46 s.
  `game-datagen` scaled up on `game:8`; 4 games played (all escaped, 0 late
  inputs, 3.9–4.0× speed-up); verify found 4/4 valid (388 events); the post
  step scaled `game-datagen` back to 0 and archived the manifest. The password
  does not appear in the log.

## Verification

| Check | Result |
|---|---|
| `docker build --no-cache --target test` for mazecore, game, minotaur, simbots | 324, 152, 21, 48 passed; ruff `All checks passed!` in each |
| Frontend test stage (`--no-cache`) | 12/12, `nginx -t` OK |
| `ruff format --check` and `ruff check` (four packages and `elk/`) | Clean |
| `python3 -m unittest discover -s elk/test` (also in `python:3.11-slim`) | 20 passed |
| `build_saved_objects.py --check`, `check_kibana.py` | Up to date; Kibana matches Git |
| `kubectl kustomize k8s` | 11 objects; `game-datagen` `replicas: 0` |
| `ansible-playbook --syntax-check` (site, elk, deploy); `elk.yml` re-run | OK; `changed=0` |
| `elk/verify-events.sh 24h` | All Phase 2 types present; `pipeline_run` "not yet" |
| Datagen image build | OK |

## Open items

1. **Theme demo push:** the one-line change above, when the demo needs it.
2. **Phase 4:** the accuracy alert rule, the Minotaur model dashboard, and the
   model gate panels on Delivery.
3. **Review the SRS amendments** under "Changed in Phase 3".

Done since the first version of this review: the commit and push
(`70979c7`, app build #8), and the `minotaur-datagen` job and its credential
(build #1).
