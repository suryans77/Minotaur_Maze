# Phase 5 gate review: scale, zero downtime and secrets

Checked on **2026-12-11** on the demo machine:

- WSL2 Ubuntu, VM 7.4 GiB.
- Minikube v1.37, docker driver, 6 GB cap; the node reports 16 CPUs.
- metrics-server and ingress addons enabled.

The design below was written and reviewed on 2026-12-11. It was then
pushed and run live on 2026-12-11 and re-checked on 2026-12-14, after a
Docker Desktop restart. The live results are in the table below; the
evidence is in the git-ignored `ops/out/` directories it names. The
gameplay and the model are unchanged: 226/226 frozen files match the
baseline, and `model.txt` is `fa5c9d9d…` in every pod.

## Exit gate ([BUILD_PLAN.md](BUILD_PLAN.md), Phase 5)

| Gate item | Status | Evidence |
|---|---|---|
| Under load, `minotaur` scales to at least 6 pods and p95 latency returns under 20 ms | **PASS** (cluster, 2026-12-11; repeated 2026-12-14) | `ops/load-test.sh`, 1,800 games each, 40 at a time, from 2 pods: run A (`ops/out/load-20261214T115056Z`) and run B (`load-20261214T121130Z`). Both 1,800/1,800 complete; the HPA reached **10** pods (run B: desired 10 at +29 s, 10 Ready at +35 s); p95 **2.67 ms** and **3.16 ms** over the whole run (Elasticsearch). Earlier run 3 (`load-20261211T163232Z`, 480 games): 10 pods, p95 2.62 ms. A single pod at 40 games now also passes: p95 5.4 ms at the new 1-CPU limit (162.7 ms at the old 0.5 CPU). See [Single-pod latency](#single-pod-latency) |
| Requests spread across pods within ±20 % of the mean | **PASS over the whole run**, every pod (2026-12-14) | Elasticsearch, every request from the start of the games to 15 s after the last: run A worst **+13.9 %**, run B worst **+16.3 %**; in every 10 s slice the worst pod was within **+1.7 %** and **−2.4 %**. History: before the A5b fix, run 2 (`load-20261211T162021Z`) steady window **FAIL** +172.4 %; after it, run 3 steady window +0.1 % but whole run **FAIL +44 %**. The remaining whole-run gap came from late scale-up, fixed by `bab3e9c` (metrics every 15 s, HPA +8 pods per step). See [Load balancing](#load-balancing) |
| A deploy during 10 running bot games drops zero games and zero requests | **PASS** (game, minotaur, frontend; 2026-12-11 and 2026-12-14) | `ops/zero-downtime-test.sh` against each Deployment (`ops/out/zdt-game-20261211T164058Z`, `zdt-minotaur-20261211T164202Z`, `zdt-frontend-20261211T164258Z`): 12/12 games complete, 0 dropped, 0 refused, 200/200 polls answered 200, each time. Re-run 2026-12-14 on app build 20 (`zdt-game-20261214T135652Z`, `zdt-minotaur-20261214T135810Z`, `zdt-frontend-20261214T135950Z`): again 12/12 games each, 0 dropped, 0 refused, every poll 200. Elasticsearch shows no `error` fallback in any window. 36 `deadline` fallbacks came from the 12 games starting together, 8 s before the game restart, and 2 during the minotaur restart: the designed rule-based move, not failed requests |
| `kubectl rollout undo` restores the previous model in one command | **PASS** | `ops/rollback.sh` (`ops/out/rollback-20261211T160605Z`): undo from `model-p4c-r2` to the rule-based `:8` image, then undo back. About 10 s each. `/api/info` and the baked-in `model_version` followed each step. The rollout history labels each revision correctly since `e824cb2`. Re-run 2026-12-14 (`rollback-20261214T140152Z`): `rollout undo --to-revision` from `minotaur:20` to `:19`, then undo back to `:20`, about 60 s each (8 pods at the time); `model.txt` `fa5c9d9d…` in every pod afterwards, `verify-model.sh` all PASS. Both images carry `model-p4c-r2`: the rule-based image is no longer in the 5-revision history |
| gitleaks finds no plaintext secret; `ansible-vault view` shows the encrypted file | **PASS** | gitleaks: 0 leaks. `ops/leak-check.sh --jenkins 10` (2026-12-14): 0 hits for all six real `.env` secrets in the tree, the history, `ops/out/` and Jenkins console logs. `ansible/group_vars/all/vault.yml` is committed encrypted (`87b022f`): `head -n1` prints `$ANSIBLE_VAULT;1.1;AES256`, and it decrypts only with the password file. Jenkins uses it through the Secret file credential `ansible-vault-password` |
| Ansible runs as seven roles from a short `site.yml` | **PASS** (live dry run, 2026-12-14) | `site.yml` has 7 roles: `common`, `docker`, `k8s_cluster`, `secrets`, `elk`, `jenkins`, `deploy`. With the vault, `--check --diff` against the live machine (`ops/out/a14-20261214T105658Z`): `ok=51 changed=0 failed=0`, with tasks from every role and no secret in the log. The ELK role also ran for real (`ansible/elk.yml`, `changed=0`), and the deploy role deployed model build 5 |

## What was built

### Scaling (FR-D-10, FR-D-12, NFR-03)

`k8s/hpa.yaml` is an `autoscaling/v2` HPA on `minotaur`: 2–10 replicas at 35 %
average CPU (FR-D-12, unchanged from the SRS).

- **Scale-up:** no stabilisation, up to +8 pods per 15 s (`bab3e9c`; it was
  +4 pods or +100 %). From 2 pods the HPA can reach 10 in one step. Measured
  2026-12-14: 10 Ready 35 s after the games started (run B), inside the SRS's
  2-minute recovery window.
- **Metrics:** metrics-server samples every 15 s instead of the Minikube
  addon's 60 s. The Ansible `k8s_cluster` role sets
  `--metric-resolution=15s` (`k8s_cluster_metrics_resolution`) and checks it
  on each run, because `minikube start` can restore the addon default.
- **Scale-down:** 180 s stabilisation, at most −2 pods per minute. Pods are
  not removed between load bursts.

`k8s/minotaur.yaml` changes:

- `replicas` removed: the HPA owns it. See the note in APPROVALS A4 about
  the first apply.
- `startupProbe` on `/health`: up to 60 s for the model to load. Then
  liveness takes over without an initial delay.
- `minReadySeconds: 5`.
- `preStop: sleep 5` and `terminationGracePeriodSeconds: 30`. The endpoint
  is removed before the process stops, so in-flight decisions finish.
- Requests 50m/96Mi (unchanged; the HPA's 35 % is of the request). CPU limit
  **1000m** since `6756b7b` (it was 500m), memory limit 192Mi. See
  [Single-pod latency](#single-pod-latency).

Other manifests:

- `k8s/game.yaml`: `replicas: 2` (FR-D-10). The container, probes, drain
  hook and 60 s grace period are unchanged (FR-D-18, checked by
  `game/test/test_drain_budget.py`).
- `k8s/frontend.yaml`: `replicas: 2`, `preStop: sleep 5`.
- `k8s/pdb.yaml`: `minAvailable: 1` for game, minotaur and frontend. A node
  drain or eviction never takes the last pod.

### Zero downtime (FR-D-16 to FR-D-18, NFR-05, CR-16)

The rollout settings were already in place: RollingUpdate,
`maxUnavailable: 0`, `maxSurge: 1`, readiness probes. The game drain is also
unchanged:

- `preStop` runs `python -m app.drain`;
- `/ready` returns 503 while draining;
- new games are refused with close 1013;
- games in progress finish within the 60 s grace period (`max_duration` 45 s
  + 10 ≤ 60).

Phase 5 adds the endpoint-removal sleeps for the stateless services and the
PDBs. The test is `ops/zero-downtime-test.sh`.

**What "zero dropped games" can and cannot mean here.** A game in progress
always finishes on its old pod. A *new* game routed to a pod that has just
started draining is refused with 1013 (try again). The browser then shows
the error and the player starts again. The test counts these separately and
does not hide them. Whether they count as "dropped" is a question for the
SRS reconciliation ([SRS_RECONCILIATION.md](SRS_RECONCILIATION.md) R14). No
client retry was added: that would be a frontend (gameplay UI) change.

### Load balancing

There are two load balancers (CR-15):

1. **The NGINX Ingress** spreads players across game pods. The session
   cookie keeps one browser on one game pod, and bots carry no cookie.
2. **ingress-nginx again, per request**, spreads decisions across minotaur
   pods (since A5b; see below). The `minotaur` ClusterIP Service stays for
   health checks and the model pipeline.

**Risk to NFR-04, as first deployed** (decisions through the ClusterIP
Service).

- `game/app/decider.py` uses one `httpx2.AsyncClient` with keep-alive. Each
  game pod reuses a few TCP connections, and kube-proxy picks a pod per
  connection, not per request.
- With 2 game pods and up to 10 minotaur pods, the spread depends on how
  many connections each client opens under concurrency. httpx opens more as
  requests overlap.
- Pods added by the HPA receive only connections opened after they become
  Ready.

The load test therefore reports the distribution in two ways, both with the
±20 % criterion unchanged:

- over the **whole run**, every pod that served a request: this is the
  NFR-04 verdict (since `c87d7d5`; until then the verdict used the steady
  window from the first sample at the peak replica count);
- per **10 s slice**, over the pods that served requests in that slice:
  this shows whether the balancer itself is even at each moment. Changing the client's connection
handling is a gameplay-service code change and is out of scope without
approval. Options are listed in the reconciliation document.

**Offline measurement (2026-12-11).** `ops/nfr04/balance_sim.py` drives
the game's own `MinotaurClient` (imported unchanged from
`game/app/decider.py`) as in the cluster:

- 2 clients, one per game pod;
- 20 games each at 10 ticks/s, with the 50 ms decision deadline;
- 6 stand-in backends, each counting requests and burning 1 ms.

It compares two balancers:

- **per connection**, a random backend for each new TCP connection, like
  kube-proxy;
- **per request**, round robin over keep-alive upstream connections, like
  ingress-nginx.

The "scale-up" scenario starts with 2 Ready backends and adds 4 after 10 s,
as the HPA would. The spread is read over the last 10 s, with all 6 Ready.
Results are in `ops/out/nfr04-sim-20261211/results.jsonl`:

| Balancer | Scenario | Requests per backend (steady window) | Max deviation | ±20 % |
|---|---|---|---|---|
| Per connection | 6 from the start | 1010, 1556, 3209, 1979, 1251, 995 | 92.5 % | FAIL |
| Per connection | 2 → 6 | 1391, 2607, 0, 1, 0, 1 | 291.1 % | FAIL |
| Per request | 6 from the start | 1666–1667 each | 0.0 % | PASS |
| Per request | 2 → 6 | 666–667 each | 0.1 % | PASS |

The cause:

- The client reuses its earliest connections first.
- It opens new ones only when requests overlap.
- Pods that become Ready after the connections exist receive almost
  nothing.

So the simulation predicted that the live test would fail NFR-04 as first
deployed. The HPA's new pods would also stay idle, which can stop the
replica count short of 6 (Phase 5 gate), because average CPU falls as idle pods
join.

**The live measurement confirmed it.** Load run 2
(`ops/out/load-20261211T162021Z`, before the fix): 10 pods at peak, p95
2.21 ms, but the steady window was a FAIL at +172.4 %. The pod shares ranged
from 1.3 % to 27.2 %.

**Contingency: per-request balancing through ingress-nginx (approval A5b).
Applied on 2026-12-11 as `9ef0ed2` and deployed by app build 14.** Load run 3
(`ops/out/load-20261211T163232Z`): every pod handled 10.0 % of requests in
the steady window, worst +0.1 % (PASS), and p95 was 2.62 ms. So the extra hop
costs well under the 20 ms budget. Infrastructure only: no gameplay, ML or
game-server code changes. The game already reads `MINOTAUR_URL`
(`game/app/main.py`).

The first version (`ops/nfr04/decide-via-ingress.patch`) reached the
controller through an ExternalName Service `minotaur-lb`. Trivy flags
ExternalName Services (AVD-KSV-0108, HIGH), so `a170488` and `78c6467`
replaced it. The current design, in `k8s/minotaur-decide.yaml`:

- The game calls the controller's own in-cluster name:
  `MINOTAUR_URL=http://ingress-nginx-controller.ingress-nginx.svc.cluster.local`
  (`k8s/game.yaml`).
- Ingress `minotaur-decide` matches that host and sends it to Service
  `minotaur`, port `http`, with `load-balance: round_robin`.
- No ExternalName Service. The live `minotaur-lb` Service was deleted after
  the game pods had rolled over to the new URL. The repository scan no
  longer reports KSV-0108.

**The whole-run gap (investigated 2026-12-14).** After A5b the balancer was
even at every moment, but over the whole of run 3 the starting pods were
+44 % above the mean. The timeline in Elasticsearch and the HPA samples
showed why:

- Run 3 started with 4 pods. The pods the HPA added served their first
  requests 56 s and 71 s into a 228 s run.
- Until then the starting pods carried all the load. Every 10 s slice was
  still even across the pods that were Ready (worst −4.2 %).
- The delay was mostly measurement: the Minikube metrics-server addon
  samples CPU every 60 s, and the HPA added at most +4 pods or +100 % per
  step.
- Readiness, ingress endpoints and connection reuse were not the cause. A
  new pod received its share from its first slice, because ingress-nginx
  balances each request over keep-alive upstream connections.

To a first approximation, the starting pods' excess over the whole run is
(10/n₀ − 1)·t₀/T, where n₀ is the starting pod count, t₀ the time to full
scale and T the run length. Within ±20 % needs T ≥ 20·t₀ when starting from
2 pods.

**The fix (`bab3e9c`, infrastructure only).**

- metrics-server samples every 15 s (Ansible `k8s_cluster` role).
- The HPA scales up by up to 8 pods per 15 s, so 2 → 10 in one step.
- The load test runs 1,800 games (about 12 minutes) instead of 480, so the
  scale-up is a small part of the run, as for a sustained load.

Scale-up now takes 23–38 s instead of 56–71 s. With T about 13 minutes, the
starting pods are 14–16 % above the mean: inside ±20 %, with little margin.
A run shorter than about 6 minutes would still fail the whole-run reading,
for the same reason. The project owner decided on 2026-12-14 that NFR-04 is
verified over a sustained run of at least 10 minutes, with the whole-run
±20 % criterion unchanged ([SRS_RECONCILIATION.md](SRS_RECONCILIATION.md)
R15).

| Run | Start pods | Full scale at | Games | Whole run, worst pod | Worst 10 s slice | p95 |
|---|---|---|---|---|---|---|
| 3 (`load-20261211T163232Z`, before) | 4 | +56 s / +71 s (new pods' first requests) | 480 | **+44 % FAIL** | −4.2 % | 2.62 ms |
| A (`load-20261214T115056Z`) | 2 | 5 pods at about +23 s, 10 at +38–41 s | 1,800 | **+13.9 % PASS** | +1.7 % (74 slices) | 2.67 ms |
| B (`load-20261214T121130Z`) | 2 | desired 10 at +29 s, 10 Ready at +35 s | 1,800 | **+16.3 % PASS** | −2.4 % (73 slices) | 3.16 ms |

In runs A and B, 281,514 and 279,762 decisions were counted. The two
starting pods each served about 32,000–32,500 requests, against
26,800–27,800 for the others. Their p95 was 3.4 ms (run A) and 6.9 ms
(run B), still well under 20 ms.

**Counting from Elasticsearch, not pod logs.** The kubelet rotates
container logs at 10 MiB, and `kubectl logs` returns only the current file.
Over a 12-minute run, each pod's log therefore keeps only its last
~9,700 requests, so pod-log totals are wrong (run A +35.6 %, run B −20.7 %,
in opposite directions). Elasticsearch keeps every request: for the same
window the two sources agreed within 0–3 requests per pod.
`ops/request_distribution.py --from-es` reads the `minotaur-*` index, and
`ops/load-test.sh` takes its verdict from it (`40ee625`). ELK must be
running for the load test. The pod-log view is still printed, for
information only.

**Costs of routing decisions through ingress-nginx:**

- One more hop: measured p95 2.6–3.2 ms end to end, against 20 ms.
- The single ingress controller pod is now on the decision path. If it is
  down, decisions fall back to rule-based, but players cannot reach the game
  then anyway.
- Anyone who can reach the ingress (`localhost:8081`, the Minikube network)
  could call `/decide` by sending the controller's host name. `/decide` is
  stateless.
- `Jenkinsfile.model` keeps verifying through `http://minotaur`, which
  stays.

**Rollback:** `git revert` of the commits and a redeploy, or `kubectl -n
minotaur set env deployment/game MINOTAUR_URL=http://minotaur` at once.

The other option needs frozen code and an explicit exception: give the
`httpx2.AsyncClient` in `game/app/decider.py` short-lived or no keep-alive
connections, so that kube-proxy picks a pod per request. It touches the
game server's decision path, so it was not used.

### Single-pod latency

The 2026-12-11 review measured p95 128.6 ms for one minotaur pod with
40 concurrent games under the 0.5-CPU limit. Re-measured on 2026-12-14
(`ops/out/latency-20261214/`), with the model pipeline's latency gate run
against `suryans77/minotaur:18` in a local container, 3,000 requests each:

| Load | CPU | p95 | p99 | Late ticks | Result |
|---|---|---|---|---|---|
| 20 games | 0.5 | 13.7 ms | 91.6 ms | 20 | PASS |
| 40 games | 0.5 | 162.7 ms | 295.3 ms | 259 | **FAIL** |
| 40 games | 1.0 | 5.4 ms | 40.0 ms | 0 | PASS |

It was a genuine gap, but in the CPU limit, not the model or the code: at
40 games the pod used its whole 0.5 CPU and requests queued. Memory stayed
under 90 MiB of 192 MiB.

`6756b7b` raises the CPU limit to 1000m. The request stays 50m, so
scheduling and the HPA's 35 % target are unchanged; the node has 16 CPUs.
One pod can now carry the full 40 games, and the HPA still adds pods for
headroom. The model pipeline's own latency gate keeps 0.5 CPU, loaded like
one pod's share of 40 games: stricter than the pod's limit.

### Secrets (FR-D-09, FR-D-20 to FR-D-22, CR-13)

| Piece | What it does |
|---|---|
| `ansible/vault.example.yml` | Lists every vault variable with a placeholder: Elasticsearch users, Kibana keys, Jenkins API, optional Telegram and ngrok |
| `ansible/scripts/vault-init.sh` | Builds `ansible/group_vars/all/vault.yml` from the existing `.env`, AES-256 via `ansible-vault encrypt`. Refuses a password file inside the repo or with loose permissions, and refuses to overwrite without `--force`. Plaintext only in a private temp dir. Never prints a value |
| `roles/secrets` | Asserts the vault is loaded. Creates the namespace, then applies only the Secrets that differ (`minotaur-elastic`), with the values on stdin, `no_log`, and only names and keys reported. Can render the ELK `.env` from the vault (`secrets_render_elk_env`) |
| `roles/elk` | Takes the elastic password from the vault first, then the environment, then `.env`, and reports which one it used (never the value) |
| `Jenkinsfile`, `Jenkinsfile.model` | `runAnsible()` passes `--vault-password-file` from the Jenkins Secret-file credential `ansible-vault-password` once `vault.yml` is in the checkout (FR-D-21). Before that, they run as today |

**Tested with dummy values** in a scratch tree, never with the real `.env`:

- encrypt, then decrypt with the password;
- a value containing quotes and `$` survives the round trip;
- the ciphertext contains no plaintext;
- overwrite refused; mode-644 password file refused;
- the `secrets` role against a stub `kubectl`: it applies a manifest with
  base64 data;
- `ansible-playbook -vvv` output contains neither the dummy value nor its
  base64.

**Ansible Vault under the equivalent-tools clause.** The course asks for
"Vault". HashiCorp Vault would add a server to run, unseal and back up on a
16 GB laptop that already hosts Minikube, ELK and Jenkins, for a handful of
static secrets. Ansible Vault gives:

- AES-256 encryption of the secrets in Git;
- one password, held by Jenkins in its credentials store;
- a role that turns them into Kubernetes Secrets.

That is the same secret lifecycle, with no extra service.

### Image scanning (NFR-08, SRS 6.2 step 9)

`ci/trivy-scan.sh` runs `aquasec/trivy:0.68.2` with a persistent cache
volume. It writes JSON for every severity and a HIGH/CRITICAL table, and
**always exits 0**. Both pipelines call it inside
`catchError(buildResult: 'SUCCESS', stageResult: 'UNSTABLE')`: a scan problem
colours the stage, never the build. Reports are archived per build.

Scan of the deployed `:19` images, 2026-12-14 (`ops/out/trivy-20261214/`;
report only, nothing suppressed or ignored):

| Image | Base | CRITICAL | HIGH | MEDIUM | LOW | UNKNOWN |
|---|---|---|---|---|---|---|
| frontend | `nginx:1.30-alpine` (Alpine 3.24.4) | 0 | 3 | 1 | 0 | 0 |
| game | `python:3.11-slim` (Debian 13.8) | 0 | 58 | 93 | 91 | 16 |
| minotaur | `python:3.11-slim` (Debian 13.8) | 0 | 58 | 99 | 92 | 16 |
| repository: dependencies | | 0 | 0 | 0 | 0 | 0 |
| repository: misconfigurations | | 0 | 3 | 10 | 10 | 0 |

**Frontend, fixed (`a0bea20`).** The frontend was built on
`nginx:1.27-alpine`, Alpine 3.21.3, which is past end of support: 3 CRITICAL
and 77 HIGH. The criticals were `brotli-libs` 1.1.0-r2 → 1.1.1-r0
(CVE-2026-111497) and `libcrypto3`/`libssl3` 3.3.3-r0 → 3.3.7-r0
(CVE-2026-31789). The fix:

- `Jenkinsfile` sets `NGINX_IMAGE = 'nginx:1.30-alpine'` (nginx 1.30.9,
  Alpine 3.24.4), passed as a build argument. `frontend/Dockerfile` is
  frozen and unchanged: it already takes `NGINX_IMAGE` as an argument.
- Frontend builds use `docker build --pull`, so a rebuilt base is picked up
  on the next build. `docker-compose.yml` and `ops/clean-rebuild.sh` use the
  same default.
- Checked: the frontend test stage (12/12 JS tests, `nginx -t`), a
  read-only container smoke test (`/healthz` 200, build stamp, `game.js`),
  app builds 18 and 19, and the live pods.

The 3 HIGH left are one BusyBox CVE (CVE-2026-140044) in `busybox`,
`busybox-binsh` and `ssl_client` 1.37.0-r31, fixed in 1.37.0-r32. The
`nginx:1.30-alpine` image does not include it yet; `--pull` takes it when
upstream rebuilds.

**game and minotaur.** 11 of the 58 HIGH have a Debian fix: `libc6`,
`libc-bin` (2.41-12+deb13u6), `openssl`, `libssl3t64` (3.5.10), `libzstd1`,
plus Python's bundled `wheel` and `jaraco.context` in the base image. The
current `python:3.11-slim` (pulled 2026-12-14, built 2026-11-24) still has the
same 58, so a rebuild cannot fix them yet. Both Dockerfiles are frozen, so
adding an `apt-get upgrade` would need an exception. The other 47 have no fix
available.

**Misconfigurations.** The tracked tree has HIGH 3, MEDIUM 10 and LOW 10.
A scan of the working copy also counts 4 MEDIUM in the git-ignored
`ops/out/` evidence. The HIGH findings:

- `k8s/filebeat.yaml` KSV014 and KSV118: Filebeat runs as root with a
  writable root filesystem, to read the node's container logs;
- `mazecore/Dockerfile` DS002: no `USER` in a build-only image, which is
  frozen.

AVD-KSV-0108 (ExternalName Service) is gone since `a170488`; see
[Load balancing](#load-balancing).

### Monitoring under load

The Platform dashboard already has:

- requests per pod;
- total requests;
- decide latency p50/p95 and latency by pod;
- active games per game pod;
- pod count;
- errors;
- fallbacks.

No new panel was needed. CPU and memory are not in Elasticsearch: there is
no Metricbeat, and adding it would cost RAM this machine does not have. They
come from `kubectl top` and the HPA status, which `ops/watch-scaling.sh`
records every 5 s.

## Resource constraint analysis (NFR-12, SRS 7.1)

| Component | SRS 7.1 budget | This machine (measured 2026-12-11) |
|---|---|---|
| Minikube | 6.0 GB | 6 GiB cap; the container uses 1.6 GiB (control plane, ingress, Filebeat, metrics-server, app). The app pods at idle: 51 Mi game, 46 Mi minotaur, 5 Mi frontend (`kubectl top`) |
| Elasticsearch + Logstash + Kibana | 3.3 GB | Stopped |
| Jenkins | 1.5 GB | JVM 0.87 GiB, plus about 1.5 GiB during a build (docker build, trainer) |
| Host OS, Docker | 1.5 GB | Windows: about 2 GB free with Chrome and VS Code open |
| **Total** | 15.3 GB of 16 GB | **Host: 15.3 GB. WSL VM: 7.4 GiB** (`.wslconfig` empty, so the default half applies) |

Expected peak inside WSL during the load test, with ELK running: about
9.2 GiB. That is about 3 GiB for Minikube with 10 minotaur pods, 3.3 GiB for
ELK, 0.9 GiB for Jenkins, 1.5 GiB for a concurrent build, and 0.5 GiB for the
kernel and cache. Options:

1. **Recommended:** `memory=10GB`, `swap=4GB` and
   `autoMemoryReclaim=gradual` in `.wslconfig` (approval A13).
   - It holds the peak and leaves Windows about 5 GB.
   - The SRS's 13 GB would leave Windows about 2 GB, less than it uses
     today.
2. Without it, run the load test with no Jenkins build running. ELK must be
   up, because the NFR-04 verdict now comes from Elasticsearch: pod logs
   rotate during a 12-minute run (see [Load balancing](#load-balancing)).
   Runs A and B on 2026-12-14 ran this way on the 7.4 GiB VM, with ELK up
   and no build.

The app's own footprint at full scale, from requests and limits:

- 10 minotaur pods: 960 Mi and 0.5 CPU requested; limits 1.9 Gi and
  10 CPU, which can be overcommitted because the node reports 16;
- 2 game pods;
- 2 frontend pods.

That fits inside the 6 GB node.

## Not done in this phase, by design

- No threshold changed: ≥ 6 replicas, ±20 %, p95 < 20 ms, 40–60 %.
- No game or model code changed to meet a Phase 5 criterion. The 2026-12-14
  fixes (metrics-server resolution, HPA step, CPU limit, decision routing,
  frontend base image) are infrastructure only.
- The design was written before anything was applied. Everything since has
  been deployed through Jenkins (app builds 14–19) and the Ansible roles, as
  recorded above.
