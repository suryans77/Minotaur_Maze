# Architecture

These diagrams describe the system as deployed at project close (app build
#20, `ea00a2f`, model `model-p4c-r2`): the gameplay and model frozen in
`7def85f`, plus the Phase 5/6 infrastructure. They render on GitHub
(Mermaid).

## 1. System

```mermaid
flowchart LR
  subgraph Browser
    UI[game page<br/>frontend/site]
  end
  subgraph Minikube["Minikube, namespace minotaur"]
    ING[NGINX Ingress<br/>cookie affinity, long WS timeout]
    FE[frontend x2<br/>nginx, static site]
    GAME[game x2<br/>FastAPI + WebSocket<br/>10 ticks/s, rules, drain]
    DEC[ingress-nginx<br/>Ingress minotaur-decide<br/>round robin per request]
    MIN[minotaur 2..10 HPA<br/>FastAPI /decide<br/>LightGBM exit predictor<br/>+ rule-based policy]
    FB[Filebeat DaemonSet<br/>kube-system]
  end
  subgraph Host["Host (WSL2)"]
    LS[Logstash<br/>beats + http 127.0.0.1:8095]
    ES[(Elasticsearch)]
    KB[Kibana<br/>4 dashboards, 3 alert rules]
    JK[Jenkins<br/>3 pipelines]
    NG[ngrok]
  end
  GH[GitHub] -- webhook --> NG --> JK
  JK -- push images --> DH[(Docker Hub)]
  JK -- ansible-playbook --> Minikube
  UI -- HTTP / WebSocket --> ING
  ING -- "/" --> FE
  ING -- "/ws, /api" --> GAME
  GAME -- "POST /decide (50 ms deadline)" --> DEC -- "minotaur Service endpoints" --> MIN
  GAME -. "fallback: same rule-based code (mazecore)" .-> GAME
  GAME & MIN -- JSON events on stdout --> FB --> LS --> ES --> KB
  JK -- pipeline_run, app/model_deployed --> LS
  ES -- "step events (or simulated games)" --> TR[trainer<br/>in Jenkinsfile.model]
```

- **Two load balancers** (CR-15): the Ingress spreads browsers across game
  pods (cookie affinity). Decisions go to the ingress controller by its
  in-cluster name (`MINOTAUR_URL`), and the `minotaur-decide` Ingress
  balances **each request** round robin over the Ready minotaur pods. The
  game server reuses keep-alive connections, so kube-proxy alone, which
  balances connections, left new HPA pods idle (NFR-04,
  [PHASE5_GATE.md](PHASE5_GATE.md#load-balancing)).
- **Statelessness** (FR-M-24): every decision request carries everything the
  decision needs. Any minotaur pod can answer, which is what lets the HPA
  add pods freely.
- **One rule-based policy, two places** (FR-M-22): `mazecore` holds the
  rule-based Minotaur. The minotaur service uses it as the ablation
  baseline; the game server uses it as its circuit breaker. A `config_hash`
  in every request makes sure both run the same gameplay configuration.

## 2. Deployment

```mermaid
flowchart TB
  subgraph node["Minikube node (6 GB cap)"]
    direction LR
    subgraph ns["namespace minotaur"]
      D1[Deployment frontend<br/>replicas 2, PDB minAvailable 1]
      D2[Deployment game<br/>replicas 2, PDB 1<br/>preStop drain, grace 60 s]
      D3[Deployment minotaur<br/>HPA 2-10 at 35% CPU, PDB 1<br/>startup/readiness /health<br/>req 50m/96Mi, lim 1000m/192Mi]
      D4[Deployment game-datagen<br/>replicas 0]
      S1((Service frontend))
      S2((Service game))
      S3((Service minotaur))
      I[Ingress minotaur-maze<br/>players]
      I2[Ingress minotaur-decide<br/>decisions, round robin]
      SEC[Secret minotaur-elastic<br/>from Ansible Vault, secrets role<br/>no pod reads it yet]
    end
  end
  subgraph ks["namespace kube-system"]
    F[DaemonSet filebeat<br/>k8s_cluster role]
  end
  I --> S1 --> D1
  I --> S2 --> D2
  D2 -- "/decide via ingress-nginx" --> I2 --> S3 --> D3
  HPA[HPA 2-10<br/>metrics every 15 s<br/>+8 pods per 15 s] -.-> D3
```

Rollout settings on every Deployment (FR-D-16/17):

- RollingUpdate with `maxUnavailable: 0` and `maxSurge: 1`;
- readiness probes;
- `revisionHistoryLimit: 5`, so `kubectl rollout undo` always has a
  revision to return to.

## 3. Delivery workflow

```mermaid
sequenceDiagram
  autonumber
  participant Dev as Developer
  participant GH as GitHub
  participant J as Jenkins
  participant DH as Docker Hub
  participant A as Ansible
  participant K as Kubernetes
  participant E as ELK
  Dev->>GH: push to main
  GH->>J: webhook (via ngrok)
  Note over J: App pipeline (Jenkinsfile)
  J->>J: gitleaks + 6 test stages (parallel, fail fast)
  J->>K: read production minotaur image (carry its model forward)
  J->>J: fun check if config/game.yaml changed (30 games, 40-60 %)
  J->>J: build game, minotaur, frontend, simbots :build
  J->>J: integration test (4 bots) || Trivy scan (report only)
  J->>DH: push :build
  J->>A: deploy.yml (vault password from Jenkins credentials)
  A->>K: kubectl apply -k (images pinned), rollout status
  J->>K: smoke test: /api/info shows the build
  J->>E: app_deployed, pipeline_run
  J->>Dev: notification
```

## 4. Model pipeline (MLOps loop)

```mermaid
flowchart LR
  subgraph train["MODE=train"]
    DS1[Data: Elasticsearch runs<br/>or simulate] --> TR[train LightGBM]
  end
  subgraph promote["MODE=promote"]
    AP[model/approved/version<br/>SHA256SUMS check] --> EV[simulate evaluation set]
  end
  TR --> G
  EV --> G
  G[Gates: quality vs production + baseline<br/>fun 40-60 %<br/>latency p95 < 20 ms under pod limits] --> V{verdict}
  V -- any FAIL --> X[build FAILED<br/>measured values in log<br/>model_trained event]
  V -- all PASS --> B[build minotaur:tag<br/>check model.txt sha in image]
  B --> SC[Trivy] --> P[push] --> DEP[deploy-model.yml<br/>rolling update minotaur only]
  DEP --> VER[verify via Service<br/>config_hash check]
  VER --> MD[model_deployed event<br/>deploy marker in Kibana]
  MD --> MON[live accuracy per model_version<br/>alert if 10 points below gate]
  MON -. drift .-> train
```

**Versioning.** A trained model is `model-<build>`. An approved model
promoted unchanged keeps its own `model_version` (e.g. `model-p4c-r2`). In
both cases:

- the image tag equals `metadata.json`'s `model_version`, which every
  decision and every event carries;
- the metadata records the commit, build, data window, rows, feature-schema
  hash, gameplay `config_hash` and every gate's measured value (FR-M-09,
  NFR-11).

The app pipeline never trains. It copies the production model out of the
running image, so an app deploy never changes the model.

## 5. Failure and recovery paths

| Failure | What happens | Requirement |
|---|---|---|
| minotaur pod slow (> 50 ms) or erroring | That decision falls back to the same rule-based code in the game server (`fallback` event, `reason: deadline` / `error`) | FR-M-22 |
| No minotaur pod at all | Every decision falls back; games continue | FR-M-22, NFR-06 |
| Model image built for another gameplay config | The service answers 409; `fallback reason: config_mismatch`; Verify marks the model build UNSTABLE | Appendix D |
| game pod replaced (deploy, eviction) | `preStop` drain: `/ready` 503, new games refused (1013), games in progress finish (≤ 45 s + margin, grace 60 s) | FR-D-18, FR-G-19 |
| Bad model passes deploy but misbehaves | `kubectl -n minotaur rollout undo deployment/minotaur` | FR-M-15 |
| Node drain | PDB keeps one pod of each Deployment | Phase 5 |
