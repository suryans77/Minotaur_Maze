# Protected operations and their approvals

Everything in this file changes a live system: the Minikube cluster, Jenkins,
Docker Hub, Elasticsearch, or the host. Each step was a separate approval.

## Status (2026-12-14)

| Step | Status | Result |
|---|---|---|
| A1 a, b, c: stage the model, commit, push | **DONE** | Pushed normally, no force. `model.txt` `fa5c9d9d…` |
| A2: create the `minotaur-model` job | **DONE** | HTTP 200, 6 parameters |
| A3: promote `model-p4c-r2` | **DONE** | Model build #1 UNSTABLE (config mismatch, by design), #5 SUCCESS |
| A4: re-run the app pipeline | **DONE** | App build #12 (fun 56.67 %), #15 SUCCESS; since then #16–#19 SUCCESS (#19 live) |
| A5: 40-game load test | **DONE** | Scaling and p95 PASS; NFR-04 FAIL before A5b |
| A5b: NFR-04 fix through ingress-nginx | **DONE** | `9ef0ed2`; NFR-04 steady window PASS, worst +0.1 %. The whole run passed only after the 2026-12-14 scale-up fix (`bab3e9c`): +13.9 % and +16.3 % in two 1,800-game runs. The ExternalName Service was replaced (`a170488`). The A5 and A5b text below is the request as written; the load test now needs ELK up ([OPERATIONS.md](OPERATIONS.md)) |
| A6: zero downtime | **DONE** | PASS for game, minotaur and frontend |
| A7: rollback | **DONE** | PASS, both directions |
| A8: fallback on Minikube | **DONE** | PASS, 12/12 games |
| A9: ELK and its configuration | **DONE** | Kibana matches Git; 3 alert rules enabled |
| A10: gate-test build | **DONE** | Model build #6 blocked at quality (36.7 % vs 45.7 %) |
| A11: vault and Jenkins credential | **DONE** | `87b022f`; credential `ansible-vault-password` checked by content hash, never printed |
| A12: Telegram | **PENDING USER ACTION** (optional) | Needs a bot token and chat ID as Jenkins credentials |
| A13: `.wslconfig` | **PENDING APPROVAL** (optional) | Not applied; the demo ran within 7.4 GiB |
| A14: `site.yml` check mode | **DONE** | `ok=51 changed=0 failed=0` (2026-12-14) |

Evidence: [PHASE4_GATE.md](PHASE4_GATE.md#live-delivery-2026-12-11-to-2026-12-14),
[PHASE5_GATE.md](PHASE5_GATE.md), [CHECKLIST.md](CHECKLIST.md). The rest of
this file is the request as it was written before the approvals.

State when this was written (2026-12-11, read-only checks):

| What | State |
|---|---|
| Git | A1a and A1b **done** (approved 2026-12-11): seven local commits `a0bb8bf`..`2739263` on `main`, on top of `origin/main` = `7def85f`. **Not pushed** (A1c). Later edits (this file, the gate docs, `ops/verify-model.sh`, `ops/nfr04/`) are uncommitted |
| Cluster (`minotaur` namespace) | `game:8`, `minotaur:8`, `frontend:8`, 1 replica each; `game-datagen` at 0. Build 8 is commit `70979c7` (Phase 3 rules, `config_hash d68fc1a5a611c6c5`), rule-based Minotaur. No HPA, no PDB, no Secret |
| Jenkins | Jobs `minotaur-maze` (app) and `minotaur-datagen`. **No `minotaur-model` job.** Last app run #9 (commit `7def85f`) failed at "Production model": the Minikube API was unreachable at the time |
| ELK | Stopped |
| Host | 15.3 GB RAM. WSL VM 7.4 GiB (`.wslconfig` empty); Minikube capped at 6 GB, using 1.6 GiB |
| Vault | No `ansible/group_vars/all/vault.yml`, no password file, no `ansible-vault-password` credential in Jenkins (credentials today: `dockerhub-creds`, `elastic-password`, `gmail-creds`) |
| Leak check | `ops/leak-check.sh --jenkins 10`: 0 hits for all six `.env` secrets in the tree, history, `ops/out/` and the last Jenkins logs |

## Recommended order

The order matters because of the app pipeline's fun check (FR-D-23). It runs
when `config/game.yaml` has changed since the last successful build (here,
since build 8). It measures the catch rate against the **production** model,
which today is the rule-based Minotaur. Under the Phase 4c rules the
rule-based Minotaur catches 28.0 % (docs/PHASE4_GATE.md), outside 40–60 %. So
the app pipeline cannot pass until `model-p4c-r2` is in production. The model
pipeline can deploy it first; the app pipeline then measures 56.7 % against
it.

```
 A13 .wslconfig (optional; FIRST if approved: its WSL restart stops everything)
 A11 steps 1-4 vault + Jenkins credential (any time before vault.yml is committed)
 A1a stage approved model copy (DONE) -> A1b seven commits (DONE) -> A1c push
   -> A2 create minotaur-model job -> A3 promote model-p4c-r2 -> A4 re-run app pipeline
   -> A9 ELK start + dashboards (G1 in Kibana) -> A5 load test (ELK stopped unless A13)
   -> [A5b NFR-04 fix + A5 again, only if A5 misses +-20 %]
   -> A6 zero-downtime -> A7 rollback -> A8 fallback on Minikube -> A10 gate-test run (G2)
 A11 step 5 commit vault.yml (after the credential) ; A14 site.yml check run ; A12 optional
```

---

---

## A1. Commit and push the working tree

**Status: (a), (b) and (c) DONE on 2026-12-11.**

| Commit | Message | Files |
|---|---|---|
| `a0bb8bf` | ci: report-only Trivy scan and build notifications | 3 |
| `c6ab9be` | model pipeline: promote an approved model unchanged | 5 |
| `0948c4a` | k8s: HPA, disruption budgets and graceful rollouts | 7 |
| `6ee6986` | ansible: vault, secrets and jenkins roles; seven-role site.yml | 16 |
| `50fbac6` | ops: load, zero-downtime, rollback, fallback and clean-rebuild tooling | 12 |
| `87b2a57` | docs: Phase 4 integration, Phase 5 and 6 gates, operations and demo | 13 |
| `2739263` | model: approve model-p4c-r2 for promotion | 3 |

Checked after each commit:

- the staged set equalled the group's list exactly;
- nothing was left staged;
- every new script is 100755.

Checked after all seven:

- `git status` is clean;
- `diff --check` is clean;
- no `vault.yml` and no attribution line;
- the committed `model.txt` SHA-256 is `fa5c9d9d…`;
- the 226 frozen files still match, and none is in the seven commits.

Three separate approvals: (a) copy the approved model into the working tree,
(b) stage and commit, (c) push. Only the files listed are staged; never
`git add .`. No commit carries an AI attribution line.

**Exec bits.** This clone has `core.fileMode=false`, so a plain `git add`
records a new script as 100644 and `ops/load-test.sh` would fail on a fresh
clone with "Permission denied". The scripts are therefore added with
`--chmod=+x`.

```bash
# (a) copy only: minotaur/model -> model/approved/model-p4c-r2/ + SHA256SUMS
ops/stage-approved-model.sh

# (b) seven commits
git add -- Jenkinsfile
git add --chmod=+x -- ci/notify.sh ci/trivy-scan.sh
git commit -m "ci: report-only Trivy scan and build notifications"

git add -- Jenkinsfile.model ansible/deploy-model.yml ansible/roles/deploy/tasks/model.yml .dockerignore
git add --chmod=+x -- ops/stage-approved-model.sh
git commit -m "model pipeline: promote an approved model unchanged"

git add -- k8s/hpa.yaml k8s/pdb.yaml k8s/frontend.yaml k8s/game.yaml k8s/minotaur.yaml \
  k8s/kustomization.yaml k8s/README.md
git commit -m "k8s: HPA, disruption budgets and graceful rollouts"

git add -- ansible/README.md ansible/site.yml ansible/group_vars/all/main.yml \
  ansible/roles/elk/defaults/main.yml ansible/roles/elk/tasks/main.yml \
  ansible/roles/jenkins/defaults/main.yml ansible/roles/jenkins/handlers/main.yml \
  ansible/roles/jenkins/tasks/main.yml ansible/roles/jenkins/templates/ngrok.env.j2 \
  ansible/roles/jenkins/templates/ngrok.service.j2 ansible/roles/jenkins/templates/pipeline-job.xml.j2 \
  ansible/roles/secrets/defaults/main.yml ansible/roles/secrets/tasks/main.yml \
  ansible/roles/secrets/templates/elk.env.j2 ansible/vault.example.yml
git add --chmod=+x -- ansible/scripts/vault-init.sh
git commit -m "ansible: vault, secrets and jenkins roles; seven-role site.yml"

git add -- .gitignore ops/request_distribution.py ops/test/test_request_distribution.py
git add --chmod=+x -- ops/lib.sh ops/watch-scaling.sh ops/load-test.sh ops/zero-downtime-test.sh \
  ops/rollback.sh ops/fallback-test.sh ops/clean-rebuild.sh ops/drift/prepare.sh ops/leak-check.sh
git commit -m "ops: load, zero-downtime, rollback, fallback and clean-rebuild tooling"

git add -- README.md docs/PHASE4_GATE.md docs/APPROVALS.md docs/ARCHITECTURE.md docs/CHECKLIST.md \
  docs/DEMO.md docs/HUMAN_TASKS.md docs/INTEGRATION_AUDIT.md docs/OPERATIONS.md docs/PHASE5_GATE.md \
  docs/PHASE6_GATE.md docs/SRS_RECONCILIATION.md docs/TRACEABILITY.md
git commit -m "docs: Phase 4 integration, Phase 5 and 6 gates, operations and demo"

# a deliberate exception to "models are never committed" (1.6 MB)
git add -- model/approved/model-p4c-r2/model.txt model/approved/model-p4c-r2/metadata.json \
  model/approved/model-p4c-r2/SHA256SUMS
git commit -m "model: approve model-p4c-r2 for promotion"

# (c) separately approved; never --force
git push origin main
```

**After each commit, check:**

- `git show --stat HEAD` lists exactly the intended files;
- `git diff --cached --quiet` (nothing left staged);
- `git ls-files -s -- '*.sh'` shows 100755 for the new scripts.

**After the last commit, check:**

- `git status --short` is empty, apart from ignored files;
- the 226 frozen files still match the baseline.

`ansible/group_vars/all/vault.yml` is **not** in these commits. It is
committed only after its Jenkins credential exists (A11, step 5).

- **Effect of the push.** The webhook starts every job. Without a
  `minotaur-model` job, only the app pipeline runs. It will **fail at the fun
  check**: about 28 % against the rule-based production, which is expected
  and harmless, because it fails before Push. `minotaur-datagen` ends
  NOT_BUILT.
- **Not recommended: creating the job (A2) before pushing.** The push would
  then start the app and model pipelines at the same time:
  - the app fun check would race the model rollout;
  - a brand-new job has no `githubPush` trigger until its first build
    anyway.

  The manual promote run in A3 is the controlled path.
- **Risk.** A red app build in Jenkins history.
- **Rollback.**
  - Commits that are not pushed: `git reset --soft HEAD~7` keeps every change
    in the working tree.
  - After the push: `git revert <sha>` and push. **Never a force-push.**
  - A failed build deploys nothing.

## A2. Create the `minotaur-model` Jenkins job

- **Purpose.** G1 and G2 need the model pipeline in Jenkins (SRS 6.3).
- **Prepared (2026-12-11).** `ops/out/a2/minotaur-model.config.xml` was
  rendered from the role's own template (`pipeline-job.xml.j2`) and
  defaults:
  - It is valid XML.
  - Its six parameters equal `Jenkinsfile.model`'s `parameters` block.
  - Its SCM block (URL, `*/main`, credential `dockerhub-creds`) matches the
    live `minotaur-maze` job (`ops/out/a2/live-minotaur-maze.config.xml`,
    read with a GET).
  - `GET /job/minotaur-model/api/json` returns 404: the job does not exist
    yet.
- **Command (fastest; uses the API token already in `.env`, never printed):**
  ```bash
  set -a; . ./.env; set +a
  curl -gsf -u "$JENKINS_USER:$JENKINS_API_TOKEN" -X POST -H 'Content-Type: application/xml' \
    --data-binary @ops/out/a2/minotaur-model.config.xml 'http://localhost:8080/createItem?name=minotaur-model'
  curl -gs -o /dev/null -w '%{http_code}\n' -u "$JENKINS_USER:$JENKINS_API_TOKEN" \
    http://localhost:8080/job/minotaur-model/api/json      # 200
  ```
- **The nightly run** (suspended since 2026-12-14, `621d84d`: the cron line
  in `Jenkinsfile.model` is commented out; see SRS_RECONCILIATION R12).
  As first written: after the job's first build, Jenkins registers the
  `Jenkinsfile.model` triggers, so a `MODE=train` run from Elasticsearch
  starts every night at 02:00.
  - That run **cannot produce or deploy a model**. `trainer` stops before
    fitting when games were played under rules other than
    `config/game.yaml` (`model/trainer/train.py`, `rule_mismatches`); the
    listed `p3-*` runs were. It also stops on fewer than 100 valid games in
    the 7-day window (`data.py`).
  - Expect one red nightly build (R12 in `SRS_RECONCILIATION.md`).
- **Other commands**, either of:
  - Jenkins UI. Go to New Item → Pipeline `minotaur-model`, then Pipeline
    from SCM → Git `https://github.com/suryans77/Minotaur_Maze.git`, branch
    `*/main`, Script Path `Jenkinsfile.model`. Tick "GitHub hook trigger for
    GITScm polling".
  - Ansible. This creates only the missing jobs. It needs
    `vault_jenkins_user`/`vault_jenkins_api_token` (A11), or `-e` values
    passed on the command line:
    ```bash
    ansible-playbook -i ansible/inventory/hosts.yml ansible/site.yml --tags jenkins \
      -e jenkins_manage_jobs=true --vault-password-file ~/.config/minotaur/vault-pass
    ```
- **Expected effect.** A new job exists. The Ansible path pre-defines its
  parameters, so the first build can be a promote run. A job created in the
  UI knows no parameters until its first build. In that case tick "This
  project is parameterized" and add at least `MODE` (choice
  `train`/`promote`) and `PROMOTE_VERSION` (string) before the first build.
  Otherwise the first build runs `MODE=train` from Elasticsearch, which
  fails harmlessly at Data or Train. Existing jobs are
  untouched: the role GETs each job and POSTs `createItem` only for a missing
  one.
- **Risk.** Low. The job only appears.
- **Rollback.** Delete the job in the UI.

## A3. Promote `model-p4c-r2` (G1)

- **Purpose.** Deploy the approved, unchanged model through the pipeline.
  Its version then shows in the game UI and in Kibana (FR-G-14, FR-M-13).
- **Command.** Jenkins → `minotaur-model` → Build with Parameters:
  `MODE=promote`, `PROMOTE_VERSION=model-p4c-r2`, the rest at their defaults.
  Or, by the API:
  ```bash
  curl -gsf -u "$JENKINS_USER:$JENKINS_API_TOKEN" -X POST \
    'http://localhost:8080/job/minotaur-model/buildWithParameters?MODE=promote&PROMOTE_VERSION=model-p4c-r2'
  ```
  Start it only after the app build that the push (A1c) triggers has
  finished. That build fails at the fun check within minutes. Running both
  at once would load the CPU during the promote run's latency gate.
- **Verification afterwards (read-only):** `ops/verify-model.sh model-p4c-r2`
  checks:
  - the image tag;
  - `model.txt` in every Ready pod against `SHA256SUMS`;
  - `/health` through the Service from a game pod;
  - `/api/info` through the Ingress;
  - `config_mismatch` fallbacks;
  - Kibana events, if ELK is up.

  After A3 alone, the first three checks should pass; the `/api/info`,
  `config_mismatch` and Kibana checks are expected to fail or be skipped
  (see below).
  After A4 and A9, every check should pass. Run against build 8 today, it
  correctly reports FAIL (rule-based, no model file).
- **What it does.**
  - Checks `model/approved/model-p4c-r2/SHA256SUMS`.
  - Simulates an evaluation set (no training).
  - Runs the quality, fun and latency gates against production (rule-based)
    and the verdict.
  - Builds `suryans77/minotaur:model-p4c-r2` and checks that `model.txt` in
    the image is byte-identical to the approved file.
  - Trivy (report only); push to Docker Hub.
  - `ansible/deploy-model.yml -e model_tag=model-p4c-r2`: rolling update of
    the minotaur Deployment only.
  - Verify; then a `model_deployed` event.
- **Expected result: UNSTABLE, not FAILED.** The running game build 8 has
  `config_hash d68fc1a5…`, the model image `711383d1…`. The minotaur service
  refuses every decision with 409, so the game falls back to rule-based for
  every decision (`fallback` with `reason: config_mismatch`) until A4. Verify
  reports exactly this. Players see no break; the Minotaur is the rule-based
  one meanwhile.
- **Measured locally** (same commands, same image, scratch copy):
  - quality 45.7 % vs 1.9 % for production and nearest exit, PASS;
  - fun 56.7 % (34/60), PASS;
  - latency p95 2.8 ms (8 games, one pod's share), PASS;
  - verdict PASS.
- **Risks.**
  - Docker Hub receives a new tag.
  - The decision path is in fallback for the minutes until A4.
  - The ELK events are lost if ELK is down (recorded as "not recorded").
- **Rollback.** `ops/rollback.sh minotaur` (history), then
  `CONFIRM=yes ops/rollback.sh minotaur`, which is
  `kubectl -n minotaur rollout undo deployment/minotaur`.

## A4. Re-run the app pipeline (completes G1; deploys Phase 4c and Phase 5 manifests)

- **Command.** Jenkins → `minotaur-maze` → Build Now (or any push).
- **What it does.**
  - The fun check runs 30 games against production `model-p4c-r2`.
    Expected about 56.7 %, PASS.
  - Builds `game`, `minotaur` (carrying `model-p4c-r2` forward), `frontend`
    and `simbots` as `:<build>`.
  - Integration test in parallel with the Trivy scan (report only); push.
  - Deploy applies `k8s/`, which now includes the HPA, the PDBs and 2
    replicas of `game` and `frontend`.
  - Smoke test, `app_deployed`, notification.
- **Expected effect.**
  - The game UI shows the new build and `model-p4c-r2`.
  - The HPA takes over the minotaur replica count (min 2).
  - Phase 4c gameplay reaches the cluster.
- **Note.** `k8s/minotaur.yaml` no longer sets `replicas` (the HPA owns it).
  The first apply after that change removes the field. The Deployment drops
  to its default of 1 for a moment, and the HPA raises it to 2 within
  seconds. Later applies never touch it.
- **Risks.**
  - More pods use more memory: about 2 × 96 Mi requests for game, 2 ×
    96 Mi for minotaur, 2 × small for frontend. That fits in the 6 GB node.
  - Games in progress on old game pods finish on the old version (60 s
    drain).
- **Rollback.** `kubectl -n minotaur rollout undo deployment/<game|minotaur|frontend>`,
  or re-run the pipeline at the previous commit. To remove the HPA and PDBs:
  `kubectl -n minotaur delete hpa/minotaur pdb/game pdb/minotaur pdb/frontend`.

## A5. 40-game load test (NFR-01, NFR-03, NFR-04; Phase 5 gate)

- **Command.** `CONFIRM=yes ops/load-test.sh` (40 games, 40 concurrent).
  Stop ELK first unless A13 is done.
- **Expected effect.**
  - The HPA scales minotaur from 2 toward 10.
  - Evidence goes to `ops/out/load-*`:
    - the replica and CPU timeline;
    - per-pod requests over the whole run and over the steady window;
    - decide p50/p95/p99/max;
    - every game's result.
- **Why it matters.** Measured locally, one pod under its limits (0.5 CPU)
  serving all 40 games gives p95 128.6 ms (FAIL). The same pod serving 8
  games gives 2.8 ms. The SRS acceptance is met only if the HPA actually
  spreads the load.
- **Known risk to NFR-04.** The game server keeps HTTP keep-alive
  connections to the minotaur Service. kube-proxy balances connections, not
  requests, so the per-pod spread may miss ±20 %. Only this test measures
  it. If it fails, it is reported as failed, not tuned to pass.
- **Risks.**
  - CPU and memory pressure on the WSL VM.
  - Players present at the time see a busier Minotaur service.
- **Rollback.** None needed. The HPA scales back down after 3 minutes
  (scale-down stabilisation 180 s).
- **Prediction (offline, 2026-12-11):** NFR-04 is expected to **FAIL** as
  deployed. The game's unchanged client behind a per-connection balancer
  gives up to 291 % deviation, and the HPA's new pods stay almost idle
  ([PHASE5_GATE.md](PHASE5_GATE.md#load-balancing)). The run still decides,
  and its result is recorded as measured.

## A5b. NFR-04 fix: decisions through ingress-nginx, per request (only if A5 fails NFR-04)

- **Action.** Apply the prepared patch, commit it, and deploy it through
  the app pipeline. Then re-run A5.
  ```bash
  git apply ops/nfr04/decide-via-ingress.patch
  # Applied as 9ef0ed2. Since a170488 the ExternalName Service below is
  # gone: the game calls the controller by its DNS name and the Ingress
  # matches that host (k8s/minotaur-decide.yaml, AVD-KSV-0108).
  git add -- k8s/minotaur-lb.yaml k8s/game.yaml k8s/kustomization.yaml
  git commit -m "k8s: balance minotaur decisions per request through ingress-nginx (NFR-04)"
  git push origin main      # starts the app pipeline, which applies k8s/
  CONFIRM=yes ops/load-test.sh
  ```
  Faster alternative for the measurement only:
  `kubectl apply -k k8s/` after `git apply`. A later pipeline run applies
  the same files, so the two never disagree once the commit is pushed.
- **What changes.**
  - The new Service `minotaur-lb` (ExternalName) points at the ingress
    controller.
  - The new Ingress `minotaur-decide` (host `minotaur-lb`, round robin)
    routes to the `minotaur` Service.
  - `game`'s `MINOTAUR_URL` changes to `http://minotaur-lb`, which rolls the
    game pods; games in progress finish on the old pods (60 s drain).
  - No gameplay, ML or game-server code changes.
- **Checked offline.**
  - `git apply --check` is clean.
  - `kubectl kustomize` renders 17 objects.
  - The server-side dry run passes, including the ingress-nginx admission
    webhook (an nginx config test).
- **Expected result.** Every Ready minotaur pod within ±20 %; offline,
  per-request balancing gives ≤ 0.1 %. p95 is still measured in the minotaur
  pods, and the extra hop adds well under 1 ms of round trip.
- **Risks.**
  - The ingress controller pod is on the decision path. If it is down,
    decisions fall back to rule-based (and players cannot reach the game
    either).
  - `/decide` becomes reachable through the ingress with
    `Host: minotaur-lb`. It is stateless.
- **Rollback.** At once:
  `kubectl -n minotaur set env deployment/game MINOTAUR_URL=http://minotaur`.
  Durably: `git revert` the commit and push.

## A6. Zero-downtime rollout under play (NFR-05, CR-16)

- **Command.** `CONFIRM=yes ops/zero-downtime-test.sh game`, then the same
  for `minotaur` and `frontend`.
- **What it does.** 12 bot games and an HTTP poll loop run during
  `kubectl rollout restart` (same image, new pods).
- **Expected effect.**
  - 0 games dropped mid-game and 0 non-200 polls.
  - Games refused at start by a draining pod (close 1013) are counted
    separately.
- **Risks.** Pods are replaced. The 60 s drain means a game rollout takes
  2–3 minutes.
- **Rollback.** Not needed (same image). `rollout undo` is available.

## A7. Rollback in one command (FR-M-15)

- **Command.** `CONFIRM=yes ops/rollback.sh minotaur`.
- **Expected effect.** minotaur returns to the previous revision, for
  example `model-p4c-r2` → the previous image. The script prints the model
  version the Service answers with.
- **Which revision is "previous".**
  - After A4, the previous minotaur revision is A3's
    `minotaur:model-p4c-r2`. A4's image carries the same model forward, so
    undo changes the image tag but not the model label.
  - To *see* the model change, run A7 right after A3 instead. Undo returns
    to build 8 (`rule-based`, shown by `ops/verify-model.sh`), and a second
    undo returns to `model-p4c-r2`.

  Both are one command each. The second option is the clearer evidence for
  "restores the previous model".
- **Rollback of the rollback.** Run it again (undo of an undo).

## A8. G6 fallback on Minikube (FR-M-22, NFR-06)

- **Command.** `CONFIRM=yes ops/fallback-test.sh`.
- **What it does.**
  - Scales minotaur to 0 for the length of 12 bot games. The HPA does not
    act on a Deployment at 0.
  - Counts the `fallback` events by reason.
  - Always restores the replica count, even on error or Ctrl-C.
- **Expected effect.** Every game completes, with `deadline` / `error`
  fallbacks logged.
- **Risks.** About a minute with no minotaur pod. Real players get the
  rule-based Minotaur meanwhile.
- **Rollback.** `kubectl -n minotaur scale deployment/minotaur --replicas=2`.
  The script's exit trap does this.

## A9. Start ELK and apply its configuration (dashboards, alert rules)

- **Command.**
  ```bash
  docker compose -f docker-compose.elk.yml --env-file .env up -d --force-recreate
  ansible-playbook -i ansible/inventory/hosts.yml ansible/elk.yml
  # read-only checks
  python3 elk/kibana/check_kibana.py          # every saved object in Git is in Kibana, unchanged, no duplicates
  elk/verify-events.sh 1h                     # event types arriving
  ops/verify-model.sh model-p4c-r2 1h         # model version in Kibana (after a game is played)
  ```
- **Why `--force-recreate`.** On 2026-12-06 the existing `minotaur-logstash`
  container could not start: Docker Desktop's staged bind mount for
  `logstash.yml` had gone stale ("not a directory"), although the file
  exists. Recreating the containers re-stages the mounts. The data is in the
  named volume `minotaur-elk-esdata`, which is kept. Elasticsearch's last
  exit (137) was a stop timeout during a normal shutdown, not an
  out-of-memory kill (`OOMKilled=false`).
- **Memory.** 4.5 GiB is available today in the 7.4 GiB VM. ELK takes about
  3.3 GiB, so without A13, do not run a Jenkins build or the load test while
  ELK is up.
- **Expected effect.** The `elk` role sets up the Elasticsearch side
  (lifecycle policy, templates, users), then imports the four dashboards and
  the three alert rules, each created or updated by ID (idempotent). The
  Filebeat DaemonSet (kube-system) is already running; it belongs to the
  `k8s_cluster` role.
- **Risks.**
  - About 3.3 GB of RAM: with Minikube at 6 GB this exceeds the 7.4 GiB VM
    (see A13).
  - Saved objects with the same IDs are overwritten. Persistent data is not
    deleted.
- **Rollback.** `docker compose -f docker-compose.elk.yml stop`. Earlier
  saved-object versions can be re-imported from Git.

## A10. Gate-test build (G2: a build blocked by a gate, in Jenkins)

- **Command.** `minotaur-model` → `MODE=train`, `DATA_SOURCE=simulate`,
  `GATE_TEST=untrained`.
- **This trains a model.** It is a controlled, deliberately weak candidate
  that is never published (`trainer train --gate-test untrained`). Approve
  it explicitly under the "no training" rule.
- **Expected effect.** The quality gate FAILS against production
  `model-p4c-r2`. The build fails in "Gate verdict" with the measured
  accuracy in the log. Nothing is pushed or deployed.
- **Risks.** CPU for a few minutes.
- **Rollback.** None needed.

## A11. Ansible Vault and its Jenkins credential (FR-D-20 to FR-D-22, CR-13)

1. **You** create a vault password file outside the repository:
   ```bash
   install -d -m 700 ~/.config/minotaur
   ( umask 077; openssl rand -base64 32 > ~/.config/minotaur/vault-pass )
   ```
2. **Build the vault from the existing `.env`.** No value is invented or
   printed. The script refuses a password file inside the repo, or one not
   mode 600/400.
   ```bash
   ansible/scripts/vault-init.sh --vault-password-file ~/.config/minotaur/vault-pass
   ```
   Check that it decrypts and has every key, without showing any value (a
   plain `ansible-vault view` would print the secrets to the terminal):
   ```bash
   ansible-vault view ansible/group_vars/all/vault.yml --vault-password-file ~/.config/minotaur/vault-pass \
     | sed -n 's/^\(vault_[a-z_]*\): ""$/\1 EMPTY/p; t; s/^\(vault_[a-z_]*\): .*/\1 set/p'
   ```
   Five ELK keys and the two Jenkins keys should read `set`. The three
   optional ones (Telegram, ngrok) should read `EMPTY`.
3. **Jenkins.** In Manage Jenkins → Credentials → System → Global → Add
   Credentials, add Kind **Secret file**, ID `ansible-vault-password`, and
   upload `~/.config/minotaur/vault-pass`. The browser reads the file from
   `\\wsl.localhost\Ubuntu\home\<you>\.config\minotaur\`. **Do this before
   committing `vault.yml`.** Once the file is in the checkout, `runAnsible`
   asks for the credential.
4. **Optional: create the Kubernetes Secret.**
   ```bash
   ansible-playbook -i ansible/inventory/hosts.yml ansible/site.yml --tags secrets \
     --vault-password-file ~/.config/minotaur/vault-pass
   ```
   This creates `minotaur-elastic` in the namespace. Values pass on stdin
   and are not logged.
5. **Commit the encrypted vault (separate approval, after step 3):**
   ```bash
   head -n1 ansible/group_vars/all/vault.yml   # must print $ANSIBLE_VAULT;1.1;AES256
   git add -- ansible/group_vars/all/vault.yml
   git commit -m "ansible: encrypted vault (FR-D-20)"
   ```
6. **Leak check**, before and after the commit, and after the first
   deploy that uses the vault:
   ```bash
   ops/leak-check.sh --jenkins 10   # real .env values vs tree, history, ops/out, Jenkins logs; prints counts only
   docker run --rm -v "$PWD:/repo:ro" -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory \
     -e GIT_CONFIG_VALUE_0=/repo ghcr.io/gitleaks/gitleaks:v8.28.0 git /repo --redact --exit-code 1
   ```
   Baseline (2026-12-11, before any vault): 0 hits in all four places,
   including `minotaur-maze` #1–#9 and `minotaur-datagen` #1.

- **Risks.**
  - A lost vault password means re-running step 2. The secrets themselves
    stay in `.env`.
  - Committing `vault.yml` before step 3 fails the next deploy.
- **Rollback.** `git rm ansible/group_vars/all/vault.yml`;
  `kubectl -n minotaur delete secret minotaur-elastic`.

## A12. Build notifications (SRS 6.2 step 13)

The pipelines always log the notification and archive `notify/notification.json`.
External delivery happens only if you add the two optional Jenkins
credentials:

- `notify-telegram-token`: Secret text, the bot token;
- `notify-telegram-chat`: Secret text, the chat id.

Nothing is sent externally until you add both. Risk: messages to that chat.
Rollback: delete the credentials.

## A13. More memory for WSL (NFR-12; resource constraint)

**Measured 2026-12-11:**

| Item | Value |
|---|---|
| Host RAM | 15.3 GB, 16 logical CPUs |
| Free on Windows | About 2 GB, with Chrome and VS Code open |
| `.wslconfig` | Present but empty, so the WSL default of half the RAM applies: 7.4 GiB |
| Minikube container | 1.6 GiB used of its 6 GiB cap (build 8, 1 replica each) |
| Jenkins JVM | 0.87 GiB |
| ELK | Stopped (SRS 7.1 budget: 3.3 GB) |

**Expected peak inside WSL during the load test with ELK running:**

| Component | Estimate |
|---|---|
| Minikube | About 3 GiB: today's 1.6 GiB plus up to 10 minotaur pods at about 100 MiB each |
| ELK | 3.3 GiB |
| Jenkins | 0.9 GiB |
| A concurrent build (docker build or trainer) | About 1.5 GiB |
| Kernel and page cache floor | About 0.5 GiB |
| **Total** | **About 9.2 GiB** |

- **Recommendation: `memory=10GB`, the minimum that holds that peak.**
  - It leaves Windows about 5 GB. Close heavy browser and IDE windows during
    the demo.
  - 13 GB (the SRS 7.1 budget) would leave Windows about 2 GB, which is less
    than it uses today, so I no longer recommend it.
  - `autoMemoryReclaim=gradual` makes WSL return its idle page cache to
    Windows. Without it, the VM keeps the cache and Windows sees the memory
    as used.
- **Not strictly required.** Every gate can run at 7.4 GiB if ELK is stopped
  during the load test (`ops/load-test.sh` reads pod logs, not Kibana) and no
  Jenkins build runs at the same time. A13 removes that juggling, and the
  risk of the OOM killer stopping Elasticsearch or a Minikube component in
  the middle of the demo.
- **Command (Windows, by you).** Put this in `%UserProfile%\.wslconfig`, which
  is empty today:
  ```ini
  [wsl2]
  memory=10GB
  swap=4GB

  [experimental]
  autoMemoryReclaim=gradual
  ```
  Then, from PowerShell, run `wsl --shutdown`, then open Ubuntu again.
- **Consequences of `wsl --shutdown`.**
  - Every WSL process stops at once: Jenkins (a build in progress is
    aborted), Docker containers in WSL, the Minikube node (all pods), ELK,
    ngrok (the public webhook URL may change on restart unless it is a
    reserved domain) and the `localhost:8081` ingress forward.
  - Docker Desktop's WSL integration also restarts.
  - Nothing persistent is lost: the Minikube disk, Elasticsearch volumes,
    Jenkins home and the git working tree are all on disk.
- **After the restart.** `jenkins`, `ngrok` and `minotaur-ingress-forward`
  are enabled systemd units and come back on their own. Then:
  ```bash
  minikube start
  sudo systemctl restart minotaur-ingress-forward sync-minikube-kubeconfig
  kubectl -n minotaur get pods
  curl -s localhost:8081/api/info
  ```
  The forward restarts because it targets the ingress controller, which
  only exists once Minikube is up. Start ELK only when it is needed (A9).
- **Check.** `free -h` in WSL shows about 9.7 GiB total.
- **Rollback.** Empty the file again, then `wsl --shutdown`.

## A14. `site.yml` against the live machine, check mode (Phase 5: seven roles)

- **Purpose.** The only runtime evidence possible here for "Ansible runs as
  seven roles from a short `site.yml`". Today it is verified statically
  (syntax check and lint).
- **Command (you, because `-K` asks for your sudo password):**
  ```bash
  ansible-playbook -i ansible/inventory/hosts.yml ansible/site.yml -K --check --diff     --skip-tags elk --vault-password-file ~/.config/minotaur/vault-pass
  ```
  Leave out `--vault-password-file` before A11. The secrets role is then
  skipped.
- **Expected effect.**
  - Each role reports what it *would* change.
  - `command` and `uri` tasks are skipped in check mode, so a later task
    that needs their output may stop the run early. That stop is a
    limitation of check mode, not a defect.
  - Nothing is installed, applied or restarted.
- **Verified read-only (2026-12-11, against `ansible-doc` for ansible-core
  2.20.1).** Every module the roles use either supports check mode or is
  skipped by it:
  - `uri`, `tempfile` and `wait_for` have no check-mode support, so they are
    skipped;
  - `command` and `shell` are skipped unless they use `creates`/`removes`;
  - `template`, `file`, `user` and `systemd_service` only report a would-be
    change;
  - `assert`, `debug`, `set_fact`, `stat` and `find` only read.

  No task sets `check_mode: false`. The two templates that carry secrets
  (`ngrok.env.j2`, `elk.env.j2`) have `no_log: true`, so `--diff` cannot
  print them.
- **Risk.** Low: read-only. `-K` caches sudo for the session.
- **Rollback.** None needed.
- **A real run** (without `--check`) re-applies the cluster settings, the
  Jenkins kubeconfig sync and the Filebeat DaemonSet, so it is a separate
  approval. It is not needed for any gate.

## Not needed

- Scaling `game-datagen` above 0. No new dataset is needed: the approved
  model is promoted as is.
- Retraining `model-p4c-r2`. The drift experiment (`ops/drift/prepare.sh`)
  trains one separate, unpublished model only if approved; see
  `docs/PHASE6_GATE.md`.
