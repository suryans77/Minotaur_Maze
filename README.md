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

**Status (2026-12-11).**

| Phase | State |
|---|---|
| 0–3 | Done and deployed: pipeline, playable game, ELK, dataset generation |
| 4 | The game and model are final (`model-p4c-r2`: 56.7 % catch rate, 45.7 % exit accuracy at mid-game vs 1.9 % for "nearest exit"). Not yet deployed through the model pipeline. [PHASE4_GATE.md](docs/PHASE4_GATE.md) |
| 5 | HPA, PDBs, zero-downtime settings, Ansible Vault, Trivy and load/rollback/fallback tests are implemented. The live runs await approval. [PHASE5_GATE.md](docs/PHASE5_GATE.md) |
| 6 | Docs, clean rebuild (PASS), notifications, drift-experiment preparation and demo pack are done. Playtest, rehearsals and video are human tasks. [PHASE6_GATE.md](docs/PHASE6_GATE.md) |

The next live steps, in order, with commands, risks and rollbacks, are in
[`docs/APPROVALS.md`](docs/APPROVALS.md).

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

```
browser ─▶ NGINX Ingress ─▶ frontend (nginx, x2)
                        └─▶ game (FastAPI + WebSocket, 10 ticks/s, x2, drain on shutdown)
                               └─ POST /decide, 50 ms deadline ─▶ minotaur Service ─▶ minotaur (x2..10, HPA)
                               └─ fallback: the same rule-based policy, in process
every pod ─ JSON events ─▶ Filebeat ─▶ Logstash ─▶ Elasticsearch ─▶ Kibana (4 dashboards, 3 alert rules)
GitHub ─ webhook via ngrok ─▶ Jenkins (app, model, datagen pipelines) ─▶ Docker Hub, Ansible ─▶ Minikube
```

Diagrams: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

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
hand; the 02:00 schedule is suspended, see `docs/SRS_RECONCILIATION.md`
R12).**

1. Data, then train.
2. Quality, fun and latency gates, then the verdict. A failing gate stops
   the build with its measured value.
3. Build `minotaur:model-<build>`, scan, push.
4. Rolling deploy of the minotaur Deployment only.
5. Verify through the Service, then the `model_deployed` event.

`MODE=promote` deploys an approved model committed under
`model/approved/<version>/` unchanged, under its own version (checked by
SHA-256).

Rollback: `kubectl -n minotaur rollout undo deployment/minotaur`.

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
| [Checklist](docs/CHECKLIST.md) | Every gate: verified, pending approval, failed or human-only |
| [Approvals](docs/APPROVALS.md) | Live operations still to run, with commands, risks and rollback |
| [Traceability](docs/TRACEABILITY.md) | Every requirement → code, tests, evidence, status |
| [SRS reconciliation](docs/SRS_RECONCILIATION.md) | Proposed SRS updates (not applied) |
| [Demo](docs/DEMO.md), [Human tasks](docs/HUMAN_TASKS.md) | Demo script, viva Q&A, checklists, playtest and rehearsal procedures |
| [CONTRIBUTING](CONTRIBUTING.md) | Branches, commits, pull requests |
