# Ansible

Playbooks for the one demo machine (WSL Ubuntu with systemd, Docker Desktop,
Minikube). They reuse what Phase 0 set up and install nothing new.

| Playbook | Runs | Who runs it |
|---|---|---|
| `site.yml` | `common`, `docker`, `k8s_cluster`, then `deploy` if `build_number` is given | You, once and after machine changes. Needs the sudo password (`-K`) |
| `deploy.yml` | `deploy` only (FR-D-08) | The Jenkins pipeline, on every build. No sudo password |

```bash
# Provision (from the repository root)
ansible-playbook -i ansible/inventory/hosts.yml ansible/site.yml -K

# Deploy one build
ansible-playbook -i ansible/inventory/hosts.yml ansible/deploy.yml \
  -e build_number=42 -e dockerhub_namespace=<docker-hub-account>
```

Always pass `-i ansible/inventory/hosts.yml`. Jenkins sets `ANSIBLE_CONFIG` to
its own `ansible.cfg`, so these playbooks do not depend on any `ansible.cfg`.

The inventory sets `ansible_become_exe: sudo.ws`. On Ubuntu 25.10 and later,
`sudo` is sudo-rs, which rewrites the `-p` prompt Ansible waits for (it prints
`[sudo: <prompt>] Password:`), so every `become` task fails with "Timed out
waiting for become success or become password prompt". `sudo.ws` is Ubuntu's
classic sudo (package `sudo`) and prints the prompt unchanged. The system-wide
`sudo` is left as sudo-rs.

## Roles

| Role | Does | Changes anything? |
|---|---|---|
| `common` | Checks Linux with systemd, the required commands, and the checkout | No |
| `docker` | Checks the Docker Desktop engine answers for the current user | No |
| `k8s_cluster` | Checks Minikube and its addons; refreshes the Jenkins kubeconfig; runs the ingress port-forward under systemd; applies Filebeat | Enables a missing addon; installs one systemd unit; applies `k8s/filebeat.yaml` |
| `deploy` | Applies `k8s/` with both images pinned to `<dockerhub_namespace>/<service>:<build_number>`, waits for both rollouts, checks the running images | Kubernetes objects in namespace `minotaur` |

`k8s_cluster` parts can be run on their own with tags: `minikube`,
`jenkins_kubeconfig` [sudo], `ingress_forward` [sudo], `filebeat`. For example,
`--tags filebeat` re-applies Filebeat, and
`--skip-tags jenkins_kubeconfig,ingress_forward` runs without sudo.

Still to come (FR-D-07): `secrets` (with the vault file in
`group_vars/all/vault.yml`), `elk` and `jenkins`.

## Variables

| Variable | Where | Meaning |
|---|---|---|
| `build_number` | `-e` (required for deploy) | Jenkins `BUILD_NUMBER`; digits only. The image tag, never `latest` |
| `dockerhub_namespace` | `-e`, or `group_vars/all/main.yml` once known | Docker Hub account holding the `game` and `minotaur` repositories |
| `ingress_forward_port` | `roles/k8s_cluster/defaults` | Port of the browser URL, default 8081 (8080 is Jenkins) |

## Opening the app

`k8s_cluster` installs `minotaur-ingress-forward.service`, a systemd unit
running

```text
kubectl -n ingress-nginx port-forward --address 127.0.0.1 service/ingress-nginx-controller 8081:80
```

as the Minikube user, with `Restart=always`. The page is at
http://localhost:8081/ from WSL and from Windows. The Ingress (`k8s/ingress.yaml`)
has no hostname, so any address works.

```bash
systemctl status minotaur-ingress-forward
journalctl -u minotaur-ingress-forward -f
```

## How deploy pins the images

The manifests in `k8s/` name placeholder images (`minotaur-maze/game:set-by-deploy`)
that are never pulled. `deploy` writes a temporary Kustomize overlay that points
at `k8s/` and sets each image to `<dockerhub_namespace>/<service>:<build_number>`,
then runs `kubectl apply -k`. A new build number changes the pod template, so
Kubernetes always rolls out, one pod at a time with `maxUnavailable: 0`.

Run as `jenkins`, `deploy` first refreshes Jenkins's kubeconfig with the Phase 0
helper `sudo -n /usr/local/sbin/sync-minikube-kubeconfig`, because the API server
port changes whenever Minikube restarts.
