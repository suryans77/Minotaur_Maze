# Operations runbook

How to run, check, test and repair the system on the demo machine. Commands
marked **(live)** change the cluster or another live service and need
approval ([APPROVALS.md](APPROVALS.md)). Everything else is read-only or
local.

## Start of day

| Step | Command | Healthy result |
|---|---|---|
| Memory | `free -h` | Enough for Minikube 6 GB + Jenkins; ELK needs about 3.3 GB more ([PHASE5_GATE.md](PHASE5_GATE.md#resource-constraint-analysis-nfr-12-srs-71)) |
| Minikube | `minikube status` / `minikube start` | `apiserver: Running` |
| Ingress forward | `curl -s localhost:8081/api/info` | `{"service":"game","build":…,"model_version":…}` |
| App | `kubectl -n minotaur get deploy,hpa,pdb,pods` | All Ready. HPA `TARGETS` a percentage, not `<unknown>` |
| Jenkins | `systemctl is-active jenkins` | `active` |
| Webhook tunnel | `systemctl is-active ngrok` | `active`. GitHub → Settings → Webhooks → Recent deliveries shows 200 |
| ELK (if needed) | `docker compose -f docker-compose.elk.yml --env-file .env up -d` **(live)**. The config is mounted as directories, which survive a Docker Desktop restart. If a container still exits with 127 ("not a directory"), add `--force-recreate`; named volumes, including the Elasticsearch data, are kept | Kibana at `localhost:5601` |

### After a WSL or Docker Desktop restart

Checked on 2026-12-14:

1. Start Docker Desktop and wait until it reports that the engine is
   running.
2. `minikube start`. The pods come back on the same images. HPA and PDBs are
   unchanged. `minikube start` re-applies its enabled addons, which can put
   metrics-server's sampling back to 60 s, so the HPA reacts up to a minute
   late. Check with `kubectl -n kube-system get deploy metrics-server -o
   jsonpath='{..args}'`; the role below sets 15 s again, and changes
   nothing if it is already set:

   ```bash
   ansible-playbook -i ansible/inventory/hosts.yml ansible/site.yml --tags minikube \
     --vault-password-file ~/.config/minotaur/vault-pass
   ```
3. The `ingress-forward` unit retries on its own; `curl -s
   localhost:8081/api/info` answers within a minute.
4. Start ELK (row above). Then `docker ps` shows `minotaur-logstash` as
   `healthy`.
5. `/api/info` shows `rule-based` until the first decisions are made. Play
   or run a few bot games, then `ops/verify-model.sh model-p4c-r2`.

## Checks (read only)

```bash
kubectl -n minotaur get deploy -o custom-columns=NAME:.metadata.name,READY:.status.readyReplicas,IMAGE:.spec.template.spec.containers[0].image
kubectl -n minotaur exec deploy/game -- python -c "import json,urllib.request;print(json.load(urllib.request.urlopen('http://minotaur/health',timeout=3)))"
kubectl -n minotaur exec deploy/game -- python -c "from mazecore.confighash import config_hash; print(config_hash())"
kubectl -n minotaur rollout history deployment/minotaur
ops/watch-scaling.sh 5            # HPA and replicas every 5 s (Ctrl-C)
ops/rollback.sh minotaur          # history only, without CONFIRM=yes
ops/verify-model.sh model-p4c-r2  # G1: tag, in-pod model.txt checksum, /health, /api/info, fallbacks, Kibana
```

The two `config_hash` values (game and minotaur) must be equal. Otherwise
every decision falls back with `config_mismatch`.

## Tests and evidence

| What | Command | Where the evidence goes |
|---|---|---|
| Whole project from a clean copy, isolated (port 18090) | `ops/clean-rebuild.sh` (or `--head`) | `ops/out/clean-rebuild-*` |
| 40-game load test **(live)**: 1,800 games, about 12 minutes of load plus a 4-minute scale-down watch. ELK must be up (the NFR-04 verdict is counted in Elasticsearch) | `CONFIRM=yes ops/load-test.sh` | `ops/out/load-*` |
| Per-pod spread over any window, from Elasticsearch (complete) | `set -a; . ./.env; set +a; ops/request_distribution.py --from-es http://localhost:9200 --after <UTC> --before <UTC> --min-requests 0 --intervals 10` | stdout, `--json-out` |
| Per-pod spread from saved pod logs (short runs only: the kubelet rotates logs at 10 MiB) | `ops/request_distribution.py --from-dir ops/out/load-*/logs --min-requests 0` | stdout, `--json-out` |
| Zero-downtime rollout **(live)** | `CONFIRM=yes ops/zero-downtime-test.sh game` | `ops/out/zdt-*` |
| Rollback **(live)** | `CONFIRM=yes ops/rollback.sh minotaur` | stdout |
| Fallback on Minikube **(live)** | `CONFIRM=yes ops/fallback-test.sh` | `ops/out/fallback-*` |
| Drift experiment plan (no training) | `ops/drift/prepare.sh` | `ops/out/drift-*/PLAN.md` |
| Stage an approved model (files only) | `ops/stage-approved-model.sh` | `model/approved/<version>/` |
| Image scan (report only) | `ci/trivy-scan.sh out image <image>...` | `out/*.json`, `out/*.txt` |
| Secret leak check (counts only, no values) | `ops/leak-check.sh --jenkins 10` | stdout; exit 1 on any hit |

## Deploying

| What | How |
|---|---|
| App build | Push to `main`, or Jenkins `minotaur-maze` → Build Now |
| Trained model | Push under `model/` or `features/`, or `minotaur-model` → `MODE=train` |
| Approved model, unchanged | Commit `model/approved/<version>/` and push, or `minotaur-model` → `MODE=promote`, `PROMOTE_VERSION=<version>` |
| By hand **(live)** | `ansible-playbook -i ansible/inventory/hosts.yml ansible/deploy.yml -e build_number=<n> -e dockerhub_namespace=suryans77` |
| Model by hand **(live)** | `ansible-playbook -i ansible/inventory/hosts.yml ansible/deploy-model.yml -e model_build=<n> -e model_tag=model-p4c-r2 -e dockerhub_namespace=suryans77 -e git_commit=<sha>` |

Add `--vault-password-file ~/.config/minotaur/vault-pass` to either
command, because `ansible/group_vars/all/vault.yml` is encrypted.

To dry-run the whole machine, read-only (A14):

```bash
ansible-playbook -i ansible/inventory/hosts.yml ansible/site.yml --check --diff \
  --vault-password-file ~/.config/minotaur/vault-pass \
  -e k8s_cluster_sync_jenkins_kubeconfig=false --skip-tags ingress_forward
```

Expected: `changed=0 failed=0`. Read-only tasks carry `check_mode: false`
so the checks still run; every write is skipped.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Jenkins: "Minikube API server did not become reachable" (run #9) | Minikube stopped | `minikube start`, then re-run the build |
| No build starts on push | ngrok down, or the job never ran once (`githubPush` registers on the first run) | `systemctl status ngrok`; GitHub Recent deliveries; run the job once by hand |
| App pipeline fails at "Fun check" with about 28 % | Production serves the rule-based Minotaur under the Phase 4c rules | Promote `model-p4c-r2` first (APPROVALS A3). Never change the band |
| Model build UNSTABLE: "gameplay configuration … decisions fall back" | Game build and model image have different `config_hash` | Run the app pipeline. It rebuilds game and minotaur with one configuration |
| Nightly model build fails at Train with a rules/maze mismatch | `model/config.yaml` lists Phase 3 dataset runs | The 02:00 schedule is suspended by the owner's decision ([SRS_RECONCILIATION.md](SRS_RECONCILIATION.md) R12); a hand-started train build still fails this way. `DATA_SOURCE=simulate` for a manual run |
| HPA `TARGETS <unknown>` | metrics-server not ready, or no CPU request | `minikube addons enable metrics-server`; `kubectl top pods`. Requests are set in `k8s/minotaur.yaml` |
| HPA does not go above 2 under load | Load not reaching minotaur (fallbacks?), or CPU below 35 % | `ops/watch-scaling.sh`; check `fallback` events; check that games run (bots output) |
| HPA reacts about a minute late | metrics-server back at `--metric-resolution=60s` (after `minikube start`) | `kubectl -n kube-system get deploy metrics-server -o jsonpath='{..args}'`; run the `minikube` tag (start-up step 2) |
| Requests uneven across minotaur pods | Game not going through ingress-nginx; pods added mid-run; a short run | `kubectl -n minotaur get deploy game -o jsonpath='{..env}'` shows the controller's DNS name; judge per 10 s slice and over a sustained run ([PHASE5_GATE.md](PHASE5_GATE.md#load-balancing)) |
| Load-test pod-log totals look wrong on a long run | Kubelet log rotation (10 MiB) | Use the Elasticsearch numbers (`--from-es`) |
| WebSocket closes with 1013 at game start | That game pod is draining (rollout) | Start again. Games in progress are not affected |
| Every decision a `fallback` with `deadline` | minotaur overloaded or scaled to 0 | `kubectl -n minotaur get hpa,pods`; restore replicas |
| Pods `Pending` | Node memory | `kubectl describe pod`; stop ELK or give WSL more memory (A13) |
| Kibana empty | ELK stopped, or Filebeat not shipping | Start ELK; `kubectl -n kube-system logs ds/filebeat` |
| `minotaur-logstash` exits with 127 | A stale Docker Desktop bind mount, after a restart | `docker compose -f docker-compose.elk.yml --env-file .env up -d --force-recreate logstash`. Data is kept |
| `minikube status` fails after a reboot | Docker Desktop not running | Start Docker Desktop, then `minikube start` |
| `ansible-playbook` asks for a vault password | `vault.yml` exists | `--vault-password-file …`; in Jenkins the `ansible-vault-password` credential |
| Trivy stage UNSTABLE | Scanner or DB download problem | Report only. The build result is unaffected; see the archived `*.err` |
| Rollback needed | Bad model or app build | `kubectl -n minotaur rollout undo deployment/<name>` |
