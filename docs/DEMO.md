# Demo pack

This pack is for the team presenting Minotaur Maze. Everything here
describes the frozen implementation (`7def85f`) and the Phase 5/6
infrastructure. Diagrams are in [ARCHITECTURE.md](ARCHITECTURE.md),
troubleshooting in [OPERATIONS.md](OPERATIONS.md#troubleshooting).

Several steps depend on live operations that had not run when this was
written ([APPROVALS.md](APPROVALS.md)):

- the model deployed through Jenkins (A3/A4);
- the HPA (A4);
- ELK (A9).

Rehearse only after they have run, and replace every "expected" below with
the measured value.

## Three-minute script (recorded video)

| Time | Show | Say |
|---|---|---|
| 0:00–0:20 | Game in the browser: fog of war, three exits, the Minotaur appears in a corridor. Footer: build and `model-p4c-r2` | "A maze game where the Minotaur is never told which exit is active. A learned model infers it from how you move. That inference is the only ML in the game." |
| 0:20–0:50 | GitHub push → Jenkins stage view (tests in parallel, fun check, build, Trivy, push, deploy, smoke) | "Every push is tested, scanned, built, pushed to Docker Hub and deployed by Ansible to Kubernetes, with no manual step." |
| 0:50–1:30 | Jenkins `minotaur-model`: the Gates stage with quality, fun and latency values; then a blocked build (gate test) with its failing number | "A model is promoted on accuracy, never on difficulty. The fun gate checks the game stays winnable: 40 to 60 % catch rate. A failing gate stops the build before Docker Hub." |
| 1:30–2:10 | `kubectl get hpa -w` during the 40-game load test; Kibana Platform: requests per pod, p95 | "Decisions are stateless, so the HPA adds pods under load and the Service spreads requests across them." |
| 2:10–2:40 | Rollout during bot games: no game dropped; then `kubectl rollout undo deployment/minotaur` | "Rolling updates with readiness probes and a drain hook: games in progress finish on the old version. Rollback is one command." |
| 2:40–3:00 | Kibana Minotaur dashboard: accuracy by model version, deploy markers, fallback panel | "Live accuracy per model version closes the loop: if it drops ten points below the gate score, an alert document is written, and the pipeline retrains." |

The ten-minute live script is SRS §10.3. Its steps 3 and 5 need a measured
speed setting; see [SRS_RECONCILIATION.md](SRS_RECONCILIATION.md) R21.

## Explanations (one per talking point)

**ML pipeline.**

- The exit predictor is a LightGBM 3-class classifier over 27 features from
  the shared `features/` module (schema `7835153e68c62c02`): position, the
  change in distance to each exit over 8 ticks, running, recent
  sight/sound.
- Labels are the game's active exit.
- Only purposeful bots train. Aimless bots are an adversarial evaluation
  set.
- Train/test is split by game hash, never by row.
- Training takes seconds on a CPU.

**MLOps loop.** telemetry (JSON events → Filebeat → Logstash →
Elasticsearch) → training (`trainer`) → three gates → versioned image →
rolling deploy → live accuracy per version → alert → retrain on a push
under `model/` or `features/`. The 02:00 schedule is suspended until a
dataset recorded under today's rules exists (SRS_RECONCILIATION R12).

**Model versioning.**

- The image tag = `model_version` = what every decision and event carries,
  and what the UI shows.
- The metadata in the image records the commit, build, data window, rows,
  feature schema, gameplay `config_hash` and every gate's measured value.
- An approved model is promoted unchanged under its own version
  (`model-p4c-r2`); its file is checked by SHA-256 in the image.

**Gates.**

| Gate | Pass condition | `model-p4c-r2` (Jenkins, model build 5) |
|---|---|---|
| Quality | Beats production and "nearest exit" at 50 % of game time | 45.7 % vs 1.9 % |
| Fun | 40–60 % catch rate over 60 games | 56.7 % |
| Latency | p95 < 20 ms at 0.5 CPU, one pod's share of 40 games | 2.95 ms |

**Failure and recovery.**

- If a decision is late (50 ms), errors or is illegal, the game server uses
  the same rule-based code in-process. The game never stops; a `fallback`
  event is logged.
- If the model image was built for a different gameplay configuration
  (`config_hash`), it is refused and the game falls back.
- Demo: `ops/fallback-test.sh` (scale minotaur to 0 mid-game).

**Scaling.**

- HPA 2–10 at 35 % CPU, scale-up up to +8 pods per 15 s (its whole
  range), scale-down after 3 minutes. metrics-server samples CPU every
  15 s (the Minikube addon's default, 60 s, made new pods a minute late).
- Each pod may use 1 CPU. One pod at 0.5 CPU serving all 40 games measured
  p95 162.7 ms; at 1 CPU, 5.4 ms. So one pod can carry the load until the
  HPA adds more.

**Zero-downtime.**

- `maxUnavailable: 0`, `maxSurge: 1`, readiness and startup probes.
- Game pods drain: `preStop` stops new games, games in progress finish
  within the 60 s grace period (the game limit is 45 s).
- PDBs keep one pod of each service during node maintenance.

**Rollback.** `kubectl -n minotaur rollout undo deployment/minotaur`. Five
revisions are kept, each annotated with the model version and build.

**Drift experiment.**

- Train a model on exit-rusher games only, then score it on backtracker
  games: accuracy should fall.
- `model-p4c-r2` (trained on both) should recover it.
- Prepared by `ops/drift/prepare.sh`: configs validated, commands written,
  nothing trained. Running it needs approval, then quote the measured
  numbers.

**Kibana walkthrough.**

- **Gameplay**: games per minute, win/loss, escape times, catch heatmap.
- **Minotaur model**: accuracy by version and by human/bot, confidence over
  game time, catch rate per version, alerts, fallbacks.
- **Platform**: requests per pod, p50/p95, active games per pod, pods,
  errors.
- **Delivery**: builds and deploys, gate results, deploy markers.

**Security.**

- gitleaks blocks any secret in the git history.
- Trivy reports image CVEs without blocking.
- Ansible Vault (AES-256) holds the application secrets in Git. Jenkins
  holds only the vault password, the Docker Hub token and the optional
  notification token.
- Every container runs as non-root, read-only, with all capabilities
  dropped.
- The `.dockerignore` allow-list keeps `.env` and `.git` out of every image.
- Anonymous access to Jenkins is disabled because ngrok exposes it.

## Viva questions and answers

1. **Why not reinforcement learning?**
   - The Minotaur only needs one hidden fact: the active exit.
   - Supervised classification on recorded games learns it in seconds. It
     is measurable against a baseline and versionable.
   - Hunting stays hand-written and testable.
2. **How do you know the model does anything?**
   - It is 45.7 % accurate at mid-game, against 1.9 % for "nearest exit"
     and a 33 % random floor.
   - The ablation shows the ML Minotaur catches 56.7 % against 28.0 % for
     the rule-based one at identical settings (1,000 games each).
3. **Why is the fun gate separate from the quality gate?** A model can be
   promoted on "closest to 50 % catch rate" while predicting at random, if
   the speed compensates. Accuracy decides promotion; settings decide
   difficulty; the fun gate checks the combination.
4. **What stops training/serving skew?** One feature module (`features/`)
   imported by both, plus a feature-schema hash the service checks.
5. **What if the model service dies?** Every decision falls back in-process
   to the same rule-based code. Games continue; `fallback` events show it
   in Kibana.
6. **Why is the game not autoscaled?** Games are stateful WebSockets
   (FR-D-13 was removed). The game is fixed at 2 replicas with a drain;
   the stateless minotaur scales.
7. **Why Ansible Vault and not HashiCorp Vault?** See the README's
   equivalent-tools paragraph: the same encryption and lifecycle, without
   another server on a 16 GB laptop.
8. **How is a model traced?** Image tag → metadata (commit, build, data,
   metrics) → `model_trained` / `model_deployed` events → Kibana deploy
   markers.
9. **How are requests balanced?** The Ingress spreads browsers over game
   pods; ingress-nginx spreads decisions over the minotaur pods per
   request. kube-proxy alone balances connections, and the game keeps
   keep-alive connections, so pods added by the HPA got almost nothing
   ([PHASE5_GATE.md](PHASE5_GATE.md#load-balancing)).
10. **What does the gate-test build prove?** That the pipeline really
    blocks. A deliberately untrained candidate fails the quality gate with
    its number in the log. It is never published, so no real failure is
    manufactured.
11. **What would you do with more time?**
    - Record a Phase 4c dataset so nightly training reads Elasticsearch
      again, and decide whether a nightly model may replace the approved
      one.
    - Run human playtests to check the 56.7 % band against people.

## Live-demo checklist

Day before:

- [ ] All [APPROVALS.md](APPROVALS.md) steps needed for the demo have run.
      Their evidence is in `ops/out/` and the gate docs.
- [ ] `.wslconfig` memory decided (A13). `free -h` shows headroom with ELK
      up.
- [ ] Docker layer cache warm: run the app pipeline once.
- [ ] A screenshot of every Jenkins stage (Build Plan Phase 6 backup).
- [ ] The recorded 3-minute video exists (a human task).

One hour before:

- [ ] `minikube status`, `kubectl -n minotaur get deploy,hpa,pdb`: all
      Ready, HPA targets numeric.
- [ ] `curl localhost:8081/api/info` shows the expected build and
      `model-p4c-r2`.
- [ ] ELK up; Kibana dashboards load; Discover shows events from the last
      5 minutes.
- [ ] `systemctl is-active jenkins ngrok`; GitHub webhook last delivery
      200.
- [ ] The demo branches and commits are prepared: a broken test, a
      balance change, a broken balance.
- [ ] `ops/load-test.sh` and `ops/zero-downtime-test.sh` dry-run messages
      read (they refuse without `CONFIRM=yes`).
- [ ] The browser is on the game, Jenkins, Kibana and a terminal with
      `kubectl get hpa -w`.

If something breaks: [OPERATIONS.md](OPERATIONS.md#troubleshooting). Steps
4, 5 and 8 of SRS §10.3 need no training and are the resilient core.
