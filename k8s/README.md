# Kubernetes manifests

| File | Objects | Applied by |
|---|---|---|
| `namespace.yaml` | Namespace `minotaur` | `deploy` role, every build |
| `game.yaml` | Deployment and ClusterIP Service `game` | `deploy` role, every build |
| `minotaur.yaml` | Deployment and ClusterIP Service `minotaur` (`/decide`, `/health`); no `replicas`, the HPA owns it | `deploy` role, every build |
| `ingress.yaml` | Ingress `minotaur-maze`: any host; `/ws` and `/api` → `game`, `/` → `frontend`; cookie affinity, long WebSocket timeouts | `deploy` role, every build |
| `frontend.yaml` | Deployment and ClusterIP Service `frontend` (nginx, static site) | `deploy` role, every build |
| `hpa.yaml` | HorizontalPodAutoscaler `minotaur`: 2–10 replicas at 35 % CPU (FR-D-12), Phase 5 | `deploy` role, every build |
| `pdb.yaml` | PodDisruptionBudgets `game`, `minotaur`, `frontend`: `minAvailable: 1`, Phase 5 | `deploy` role, every build |
| `datagen.yaml` | Deployment `game-datagen` (`replicas: 0`) and NodePort Service `game-datagen` (30800), Phase 3 | `deploy` role, every build. Scaled up only by `Jenkinsfile.datagen` |
| `kustomization.yaml` | Lists the files above | |
| `filebeat.yaml` | Filebeat DaemonSet, its ConfigMap and read-only RBAC, in `kube-system` | `k8s_cluster` role |

Don't apply `k8s/` directly. Its images are placeholders; the `deploy` role pins
them to the build (see `ansible/README.md`). To preview what a build applies:

```bash
d=$(mktemp -d); cat > "$d/kustomization.yaml" <<EOF
resources: [$(realpath --relative-to="$d" k8s)]
images:
  - {name: minotaur-maze/game, newName: <account>/game, newTag: "42"}
  - {name: minotaur-maze/minotaur, newName: <account>/minotaur, newTag: "42"}
EOF
kubectl kustomize "$d"
```

## game-datagen (Phase 3)

A second game server for the bot dataset only (`simbots/simbots/datagen.py`).
It runs the same image as `game`, pinned to the build by the same `images:`
entry, with `GAME_TIME_SCALE=4`: ticks are 25 ms apart instead of 100 ms, and
the games are otherwise identical (`game/test/test_time_scale.py`). It is not
in the Ingress, its pods do not match the `game` Service, and every deploy
resets it to `replicas: 0`. The NodePort is reached only from the Docker
network Minikube runs on, where the datagen container runs. Its decisions go
to the real `minotaur` Service, so the job keeps concurrency low.

```bash
kubectl -n minotaur scale deployment/game-datagen --replicas=1   # Jenkinsfile.datagen does this
kubectl -n minotaur scale deployment/game-datagen --replicas=0   # and always this afterwards
```

## Settings (Phase 5)

- **Replicas:**
  - `game` 2 and `frontend` 2 (FR-D-10);
  - `minotaur` 2–10 under the HPA. Scale-up: up to +8 pods per 15 s, so
    2 → 10 in one step; metrics-server samples every 15 s (the
    `k8s_cluster` role). Scale-down: 180 s stabilisation, at most −2 pods
    per minute.
  - The first apply after `replicas` was removed from `minotaur.yaml` sets
    the Deployment to the default 1 for a moment; the HPA raises it to 2.
- **Rolling updates:** `maxUnavailable: 0`, `maxSurge: 1` (FR-D-16);
  `revisionHistoryLimit: 5` for `kubectl rollout undo`.
- **Probes:** readiness and liveness on `/health` (FR-D-17). `minotaur` also
  has a startup probe of up to 60 s while the model loads, and
  `minReadySeconds: 5`.
- **Shutdown:**
  - `game`: `preStop` drain (`python -m app.drain`): `/ready` 503, new games
    refused with 1013, games in progress finish. `terminationGracePeriodSeconds:
    60` ≥ the 45 s game limit + 10 s (`game/test/test_drain_budget.py`).
  - `minotaur` and `frontend`: `preStop` sleep 5 s, so the endpoint is gone
    before the process stops. Grace period 30 s for `minotaur`.
- **Requests and limits:**

  | Pod | Requests | Limits |
  |---|---|---|
  | game | 100m CPU, 128Mi | 500m CPU, 256Mi |
  | minotaur | 50m CPU, 96Mi | 1000m CPU, 192Mi |
  | filebeat | 50m CPU, 100Mi | 200m CPU, 200Mi |

  The CPU request is what the HPA's 35 % refers to. The latency gate
  (`Jenkinsfile.model`) measures the model under the minotaur limits.
- **Security:** app pods run as uid 10001 with a read-only root filesystem,
  no privilege escalation, all capabilities dropped, and no service account
  token. Filebeat runs as root, because the node's log files are root-only;
  its log mounts are read-only.

Tests that use these settings (live; need approval, see `docs/APPROVALS.md`):
`ops/load-test.sh`, `ops/zero-downtime-test.sh`, `ops/rollback.sh`,
`ops/fallback-test.sh`.
