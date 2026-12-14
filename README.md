# Minotaur Maze

A browser maze game with a learned Minotaur, delivered by a complete
DevOps/MLOps toolchain.

You have 45 seconds to reach the active exit of a 25×25 maze while a
Minotaur hunts you. It sees you only along a clear straight corridor and
hears you when you run. It is never told which of the three exits is active.
A LightGBM model infers that from how you move, and the Minotaur waits for
you on your predicted path.

Every push is tested, scanned, built, pushed to Docker Hub and deployed by
Ansible to Kubernetes by Jenkins. Every model is trained, gated on accuracy,
fun and latency, versioned as an image and rolled out the same way. Every
event goes to ELK.

## Status: implementation complete, deployment verified (2026-12-14)

| | |
|---|---|
| Deployed | App build **#20** (`ea00a2f`) verified at close: `game`, `minotaur`, `frontend` on Minikube. Later commits change documentation only; each push rebuilds the same code |
| Model | **`model-p4c-r2`** (`model.txt` `fa5c9d9d…`): 56.7 % catch rate, 45.7 % exit accuracy at mid-game vs 1.9 % for "nearest exit", out-catches the rule-based Minotaur (56.7 % vs 28.0 %) |
| Phase 4 | **PASS**: model deployed by Jenkins and shown in the UI and Kibana; a weak model blocked by the quality gate; fun, quality, ML-vs-rules, fallback, latency |
| Phase 5 | **PASS**: 2 → 10 pods under 1,800 games, p95 2.7–3.2 ms; requests within ±20 % per pod over a sustained run (+13.9 %, +16.3 %); zero dropped games during rollouts of all three Deployments; one-command rollback; Ansible Vault; seven roles |
| Phase 6 | **PASS** for the engineering work: docs, traceability, SRS reconciled, clean rebuild, notifications. Human tasks remain: playtest, cross-explain, rehearsals, screenshots ([HUMAN_TASKS.md](docs/HUMAN_TASKS.md)) |

Known limitations: the nightly 02:00 training run is suspended by decision
(the approved model is not replaced automatically); NFR-04 needs a load run
of at least 10 minutes; the base images carry inherited HIGH CVEs awaiting
upstream fixes (0 CRITICAL). Details: [CHECKLIST.md](docs/CHECKLIST.md).

## How to play

| Key | Action |
|---|---|
| Arrow keys or WASD | Move |
| Hold Shift | Run: 2 cells per step, but the Minotaur hears it within 15 cells |

- Reach the pulsing gold exit. It is the exit furthest from where you start.
- The green cells around each exit are safe zones. The Minotaur cannot
  enter them.
- You are caught if the Minotaur reaches your cell. The game times out
  after 45 s.
- You are always a little faster than the Minotaur (0.81 vs 0.8 moves per
  tick).
- When you escape, the game shows where the Minotaur was.

The rules live in [`config/game.yaml`](config/game.yaml) and the level in
[`levels/maze.json`](levels/maze.json). Both are baked into the images, so a
build number identifies its balance settings.

## Architecture

```mermaid
flowchart TB
  P(["Player browser"]) -- "HTTP + WebSocket" --> ING

  subgraph K8S["Kubernetes (Minikube), namespace minotaur"]
    direction TB
    ING["NGINX Ingress - load balancer 1<br/>cookie affinity, long WebSocket timeout"]
    FE["frontend x2<br/>nginx, canvas client"]
    GAME["game x2<br/>FastAPI + WebSocket, 10 ticks/s<br/>rules, fallback, drain"]
    DEC["ingress-nginx - load balancer 2<br/>round robin per decision"]
    MIN["minotaur 2-10 pods<br/>POST /decide, LightGBM model-p4c-r2"]
    HPA["HPA: 35 % CPU<br/>+8 pods per 15 s"]
    ING -- "/" --> FE
    ING -- "/ws, /api" --> GAME
    GAME -- "POST /decide, 50 ms deadline" --> DEC --> MIN
    HPA -. scales .-> MIN
  end

  subgraph OBS["Observability"]
    direction LR
    FB["Filebeat DaemonSet"] --> LS["Logstash"] --> ES[("Elasticsearch")] --> KB["Kibana<br/>4 dashboards, 3 alerts"]
  end

  subgraph CICD["Delivery"]
    direction LR
    GH["GitHub"] -- "webhook via ngrok" --> JK["Jenkins<br/>app, model, datagen"] -- images --> DH[("Docker Hub")]
  end

  GAME & MIN -- "JSON events" --> FB
  JK -- "Ansible deploy" --> K8S
  ES -. "training data" .-> JK
```

**One game tick.** The game server owns the rules; the Minotaur service only
decides. It is never told the active exit.

```mermaid
sequenceDiagram
  participant B as Browser
  participant G as game pod
  participant L as ingress-nginx
  participant M as minotaur pod
  participant E as ELK
  B->>G: move (arrow keys, Shift to run)
  Note over G: tick: apply the player's move,<br/>sight and noise
  G->>L: POST /decide (stateless, no active exit)
  L->>M: next minotaur pod (round robin)
  M-->>G: move, predicted exit, model_version
  alt slow (> 50 ms), error or illegal move
    G->>G: rule-based fallback (mazecore)
  end
  G-->>B: state, 10 times per second
  G->>E: step, decision, fallback events
```

**Delivery and MLOps.** Every push runs the app pipeline. A push under
`model/` or `features/` also runs the model pipeline, which deploys a model
only if every gate passes.

```mermaid
flowchart TB
  PUSH["git push to main"] --> APP & MODEL

  subgraph APP["App pipeline (every push)"]
    direction LR
    A1["gitleaks<br/>6 test stages"] --> A2["fun check<br/>if game.yaml changed"] --> A3["build images<br/>integration test<br/>Trivy"] --> A4["push to<br/>Docker Hub"] --> A5["Ansible<br/>rolling deploy<br/>smoke test"]
  end

  subgraph MODEL["Model pipeline (model/ or features/ changed)"]
    direction LR
    M1["data: Elasticsearch,<br/>simulated games or<br/>an approved model"] --> M2["train<br/>LightGBM"] --> M3{"gates: quality,<br/>fun 40-60 %,<br/>p95 < 20 ms"}
    M3 -- "all PASS" --> M4["minotaur:model-tag<br/>Trivy, push,<br/>deploy, verify"]
    M3 -- "any FAIL" --> MX["build stops,<br/>nothing deployed"]
  end

  APP -- "deploy" --> LIVE["Live on Kubernetes<br/>rollback: kubectl rollout undo"]
  MODEL -- "deploy if every gate passes" --> LIVE
  LIVE --> MON["Kibana: accuracy per model version<br/>alert 10 points below the gate"]
  MON -. "drift: retrain" .-> MODEL
```

More diagrams (deployment objects, failure paths):
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Repository layout

| Path | What |
|---|---|
| [`mazecore/`](mazecore) | Shared core: maze, rules, perception, A*, rule-based and ML hunting (path prediction, interception), settings, `config_hash`, event log |
| [`game/`](game) | Game server: WebSocket `/ws`, `/api/info`, tick loop, fallback, drain |
| [`minotaur/`](minotaur) | Minotaur service: `POST /decide`, `/health`. Serves the model baked into `minotaur/model/` |
| [`features/`](features) | The one feature module used by training and serving (FR-M-23) |
| [`model/`](model) | Trainer: fetch/simulate, train, quality/fun/latency gates, verdict, ablation, sweep; `config.yaml` |
| [`frontend/`](frontend) | Canvas client served by nginx |
| [`simbots/`](simbots) | Four scripted bots through the real protocol; the dataset generator |
| [`levels/`](levels), [`config/`](config) | Level and game settings |
| [`k8s/`](k8s) | Deployments, Services, Ingress, HPA, PDBs; Filebeat |
| [`ansible/`](ansible) | Seven roles, `site.yml`, `deploy.yml`, `deploy-model.yml`, `elk.yml`; Ansible Vault |
| [`elk/`](elk), `docker-compose.elk.yml` | ELK configuration, dashboards and alert rules as code |
| [`ci/`](ci) | Trivy scan and build notification scripts used by the pipelines |
| [`ops/`](ops) | Load, zero-downtime, rollback, fallback and clean-rebuild tests; drift experiment; approved-model staging |
| `Jenkinsfile`, `Jenkinsfile.model`, `Jenkinsfile.datagen` | App, model and dataset pipelines |
| [`docs/`](docs) | SRS, Build Plan, phase gates, architecture, operations, traceability, demo |

## Run it locally

You need Docker with Compose v2.

```sh
docker compose up -d --build --wait        # play at http://localhost:8090/
docker compose --profile bots run --rm simbots \
  --url ws://frontend:8080/ws --games-per-style 10 --concurrency 4
docker compose down
```

A local build serves the rule-based Minotaur unless a model is placed in
`minotaur/model/`. The pipelines do that.

## Tests

```sh
for p in mazecore features game minotaur simbots model; do
  (cd $p && uv sync && uv run pytest -q && uv run ruff check . && uv run ruff format --check .)
done
docker build --output type=cacheonly -f frontend/Dockerfile --build-arg NGINX_IMAGE=nginx:1.30-alpine --target test .   # JS tests + nginx -t
python3 -m unittest discover -s elk/test                                       # ELK config as code
ops/clean-rebuild.sh                                                           # everything, from a clean copy
```

## Pipelines

**App (`Jenkinsfile`, every push).**

1. gitleaks and six test stages in parallel.
2. Copy the production model out of the running image (an app build never
   changes the model).
3. Fun check when `config/game.yaml` changed: 30 games, 40–60 %.
4. Build `<service>:<build>`.
5. Integration test (four bots) in parallel with the Trivy scan (report
   only).
6. Push.
7. Ansible deploy.
8. Smoke test.
9. Deploy event and notification.

**Model (`Jenkinsfile.model`, pushes under `model/` or `features/`, or by
hand; the 02:00 schedule is suspended by decision, see
`docs/SRS_RECONCILIATION.md` R12).**

1. Data, then train.
2. Quality, fun and latency gates, then the verdict. A failing gate stops
   the build with its measured value.
3. Build `minotaur:model-<build>`, scan, push.
4. Rolling deploy of the minotaur Deployment only.
5. Verify through the Service, then the `model_deployed` event.

`MODE=promote` deploys an approved model committed under
`model/approved/<version>/` unchanged, under its own version (checked by
SHA-256).

Rollback: `kubectl -n minotaur rollout undo deployment/minotaur` (about a
minute; tested in both directions on 2026-12-11 and 2026-12-14).

## Secrets: why Ansible Vault

The course asks for secure storage with "Vault". We use **Ansible Vault**
under the guidelines' equivalent-tools clause.

- The Elasticsearch credentials, the Kibana encryption keys and the
  notification token are encrypted with AES-256 in
  `ansible/group_vars/all/vault.yml`.
- The `secrets` role turns them into Kubernetes Secrets.
- Jenkins keeps only the vault password (as a Secret-file credential passed
  with `--vault-password-file`), the Docker Hub token and the optional
  notification token.

HashiCorp Vault would provide the same guarantees for these few static
secrets, but it adds a server to run, unseal and back up. On a 16 GB laptop
that already hosts Minikube, ELK and Jenkins, that is cost without benefit.
gitleaks in the pipeline blocks any plaintext secret in the Git history.
Setup: [`ansible/README.md`](ansible/README.md#vault).

## Documentation

| Document | For |
|---|---|
| [SRS](docs/SRS.md), [Build Plan](docs/BUILD_PLAN.md) | Requirements and phases |
| [PHASE4](docs/PHASE4_GATE.md), [PHASE5](docs/PHASE5_GATE.md), [PHASE6](docs/PHASE6_GATE.md) gate reviews | Evidence per phase |
| [Architecture](docs/ARCHITECTURE.md) | System, deployment, delivery and MLOps diagrams |
| [Operations](docs/OPERATIONS.md) | Runbook and troubleshooting |
| [Checklist](docs/CHECKLIST.md) | Project status; every gate with its evidence; limitations; human-only tasks |
| [Approvals](docs/APPROVALS.md) | The live operations that were approved and run, with commands, risks and rollback |
| [Traceability](docs/TRACEABILITY.md) | Every requirement → code, tests, evidence, status |
| [SRS reconciliation](docs/SRS_RECONCILIATION.md) | Where the delivered system differed from the SRS, and how each item was resolved |
| [Demo](docs/DEMO.md), [Human tasks](docs/HUMAN_TASKS.md) | Demo script, viva Q&A, checklists, playtest and rehearsal procedures |
| [CONTRIBUTING](CONTRIBUTING.md) | Branches, commits, pull requests |
