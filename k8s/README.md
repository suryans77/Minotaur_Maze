# Kubernetes manifests

| File | Objects | Applied by |
|---|---|---|
| `namespace.yaml` | Namespace `minotaur` | `deploy` role, every build |
| `game.yaml` | Deployment and ClusterIP Service `game` | `deploy` role, every build |
| `minotaur.yaml` | Deployment and ClusterIP Service `minotaur` (Phase 1: `/health` only) | `deploy` role, every build |
| `ingress.yaml` | Ingress `minotaur-maze`: any host, `/` → `game` | `deploy` role, every build |
| `kustomization.yaml` | Lists the four files above | |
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

## Phase 1 settings

- **Replicas:** 1 each, to fit the 16 GB machine. FR-D-10's two replicas and
  the HPA come in Phase 4.
- **Rolling updates:** `maxUnavailable: 0`, `maxSurge: 1` (FR-D-16).
- **Probes:** readiness and liveness on `/health` (FR-D-17).
- **Requests and limits:**

  | Pod | Requests | Limits |
  |---|---|---|
  | game | 100m CPU, 128Mi | 500m CPU, 256Mi |
  | minotaur | 50m CPU, 96Mi | 500m CPU, 192Mi |
  | filebeat | 50m CPU, 100Mi | 200m CPU, 200Mi |

- **Security:** app pods run as uid 10001 with a read-only root filesystem, no
  privilege escalation, all capabilities dropped, and no service account token.
  Filebeat runs as root, because the node's log files are root-only; its log
  mounts are read-only.
- **Not yet:** WebSocket timeouts and session affinity on the Ingress (Phase 2);
  `preStop` drain and the 60 s grace period (Phase 4).
