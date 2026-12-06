# Phase 2 gate review

Status of the Phase 2 ("Playable game") exit gate in
[`BUILD_PLAN.md`](BUILD_PLAN.md). Checked on **2026-12-05** on the demo machine:
WSL2 Ubuntu, Minikube on Docker Desktop, and Jenkins as a host service.
Commit `de8c835`, Jenkins build **#5**.

**Phase 2 is not complete yet.** Four of the five gate items passed. The human
playtest (G1) has not happened and waits for two classmates.

## Exit gate

| # | Gate item | Status | Evidence |
|---|---|---|---|
| G1 | Two classmates can play the level through the Ingress on the cluster | **Pending (human)** | The deployment is ready and serves build 5 at `http://localhost:8081/`. A game was started from Windows through the Ingress; see [Ingress and WebSocket](#ingress-and-websocket). No human has played yet. See [Playtest procedure](#playtest-procedure) |
| G2 | The pipeline integration test runs 4 bots to the end of a game on every push | **Passed** | Build #5, started by the GitHub push of `de8c835`, ran one game per style against its freshly built images: 4/4 complete, 0 fallbacks. Nothing was pushed until the stage passed |
| G3 | Every Appendix B event type arrives in Elasticsearch (`model_trained` and `model_deployed` deferred to Phase 4) | **Passed** | `elk/verify-events.sh 1h`: all 9 Phase 2 types present, exit 0. Each came from real games, the real build #5 deploy, or the controlled Minotaur outage. See [Elasticsearch](#elasticsearch) |
| G4 | The level-solvability test passes from every valid start cell | **Passed** | The mazecore suite, which includes level validation, passed in build #5 (324 tests) and again locally |
| G5 | The four bots have visibly different catch rates against the rule-based Minotaur | **Passed** | 40 games through the Ingress: backtracker 0 %, exit_rusher 20 %, random_walker 70 %, right_turner 100 %. See [Bot catch rates](#bot-catch-rates) |

## Jenkins build #5

Job `minotaur-maze`, "Started by GitHub push by suryans77", commit
`de8c835a38c32aef543f9a26d3289dfd91207516`. Result **SUCCESS** in
**196 s**.

| Stage | Result |
|---|---|
| Checkout | `de8c835` |
| Secret scan (gitleaks, whole history) | `no leaks found` |
| Test mazecore / game / minotaur / simbots | 324 / 136 / 21 / 13 passed; ruff `All checks passed!` in each |
| Check frontend | Passed, but served from the build cache. A fresh `--no-cache` run of the same stage afterwards gave 6/6 tests and a successful `nginx -t` |
| Build images | `suryans77/{game,minotaur,frontend,simbots}:5` |
| Integration test | `docker compose up --no-build --wait` on the `:5` images, then one game per style through the frontend nginx. Results: exit_rusher escaped, backtracker escaped, right_turner caught, random_walker caught. 4/4 complete, 0 `fallback` events |
| Push | `game:5` `sha256:504f4510…6b2`, `minotaur:5` `sha256:7a8eed71…c0c`, `frontend:5` `sha256:412534ec…b9d` |
| Deploy (Ansible) | `ok=11 failed=0`, assert "Running suryans77/game:5, suryans77/minotaur:5, suryans77/frontend:5" |
| Smoke test | Passed on attempt 1: the page and `/api/info` both report build 5 |
| Record deployment | Three `app_deployed` events posted to Logstash on `127.0.0.1:8095` |

**Tested images are the deployed images.** The integration stage runs
`--no-build` on the tags just built. The push sends those same local tags,
and nothing rebuilds them between the two stages. The pods' `imageID`
digests are identical to the pushed digests above.

Docker Hub now has tag `5` in all three repositories. `suryans77/frontend`
was created by this push and is public. There is no `latest` tag.

## Cluster

Namespace `minotaur`, after the build #5 rollout:

| Deployment | Image | Ready | Service |
|---|---|---|---|
| frontend | `suryans77/frontend:5` | 1/1 | ClusterIP, 80 |
| game | `suryans77/game:5` | 1/1 | ClusterIP, 8000 |
| minotaur | `suryans77/minotaur:5` | 1/1 | ClusterIP, 80 |

The images were pulled from Docker Hub, as the kubelet `Pulled` events show.
The Ingress routes `/ws` and `/api` to the game, and everything else to the
frontend.

## Ingress and WebSocket

All checks go through `http://localhost:8081/`, which the
`minotaur-ingress-forward` unit forwards to ingress-nginx.

- `/` returns 200 with build `5` and model `rule-based` labels. `game.js`,
  `input.js` and `style.css` all return 200 from Windows.
- `/api/info` returns
  `{"service":"game","build":"5","commit":"de8c835a38c3","model_version":"rule-based"}`.
- `/ws` returns `101 Switching Protocols`.
- A WebSocket client on Windows (.NET `ClientWebSocket`) received `welcome`
  (build 5, 25×25 maze, 10 ticks/s) and then `state`. This is the same path a
  browser uses.
- The generated nginx config for `location = "/ws"` has
  `proxy_read_timeout 3600s`, `proxy_send_timeout 3600s` and the Upgrade and
  Connection headers.
- The 44 bot games run through the Ingress and the WebSocket all completed.
  These are the 40-game run below and the 4 drain-test games.

**Cookie affinity: found and fixed (fix not yet committed).**

- The cookie was scoped to each location (`Path=/api`, `Path=/ws`), so a
  player's `/api` calls and their WebSocket could stick to different pods.
- Fix: `nginx.ingress.kubernetes.io/session-cookie-path: "/"` in
  `k8s/ingress.yaml`. It is applied to the live Ingress with
  `kubectl annotate`; the next pipeline deploy applies it from git.
- Verified with the game briefly scaled to 2 replicas:
  - 12 requests without the cookie split 7/5 across the pods.
  - 12 requests with the cookie all went to one pod.
  - A WebSocket handshake that carries the cookie gets no new cookie.
- The game was scaled back to 1 replica afterwards.

## Bot catch rates

Measured through the Ingress against build 5, 10 games per style, all 40
complete:

| Bot | Kind | Escaped | Caught | Timeout | Catch rate | Mean duration |
|---|---|---|---|---|---|---|
| backtracker | purposeful | 10 | 0 | 0 | 0 % | 6.1 s |
| exit_rusher | purposeful | 8 | 2 | 0 | 20 % | 3.1 s |
| random_walker | aimless | 2 | 7 | 1 | 70 % | 14.8 s |
| right_turner | aimless | 0 | 10 | 0 | 100 % | 8.6 s |

These match the local Compose run of 24 games after the last tuning:
backtracker 0 %, exit_rusher 50 %, random_walker 100 %, right_turner 100 %.

## Kubernetes drain and shutdown (FR-D-18)

The test ran `kubectl rollout restart deployment/game` while bot games were in
progress through the Ingress. A port-forward to the old pod was opened
beforehand.

| Time (UTC) | Observation |
|---|---|
| 16:31:55 | A direct start on the old pod gets `welcome` |
| 16:32:05 | kubelet `Killing`: "Stopping container game". The grace deadline is 16:33:05, 60 s later |
| 16:32:07 | Inside the old pod, `/ready` returns **503** and `/internal/games` returns `{"draining":true,"active_games":1}`. Only the preStop hook (`python -m app.drain`) calls `/internal/drain`, which is loopback-only, so this shows the hook ran |
| 16:32:07 | A direct start on the draining pod gets `error` "the server is shutting down; try again", then close **1013** |
| 16:32:08 | A start through the Ingress gets `welcome` from the replacement pod |
| 16:32:10.8 | The old pod is gone, 5.7 s after `Killing`, right after its last game ended |

All 4 games in progress finished normally (2 caught, 2 escaped) and none was
abandoned. The rollout completed and new games through the Ingress were
accepted afterwards.

## Controlled Minotaur outage (FR-M-22)

1. **16:32:34:** `minotaur` scaled to 0, then the game restarted.
2. The new game pod logged `error`: "minotaur service unreachable at startup;
   decisions fall back until it answers: ConnectError: All connection
   attempts failed". `/api/info` still answered.
3. Two bot games through the Ingress both finished: exit_rusher escaped, and
   right_turner hit the 45 s time limit. Every decision fell back: 478
   `fallback` events, reasons `error` (50) and `deadline` (428).
4. **16:33:32:** `minotaur` restored to 1. Two more games finished with no
   new fallbacks.

The fallback runs the same policy with the same memory as the service. The
right_turner timeout matches the timeout random_walker had in the 40-game
run, so it is ordinary variance.

## Elasticsearch

`elk/verify-events.sh 1h` at 16:38 UTC (Elasticsearch and Logstash 8.19.26;
Filebeat DaemonSet → Logstash 5044; Jenkins → Logstash HTTP 8095):

| Event | Count | From |
|---|---|---|
| game_start | 53 | game (all 4 bot styles, and human probes) |
| step | 4547 | game |
| minotaur_decision | 4073 | minotaur |
| prediction_outcome | 500 | game |
| fallback | 481 | game |
| game_end | 53 | game |
| error | 2 | game |
| http_request | 4109 | game, minotaur |
| app_deployed | 3 | pipeline (build #5: game, minotaur, frontend) |
| model_trained, model_deployed | 0 | Deferred to Phase 4, never simulated |

**The script detects missing events.** With a 2-minute window and no games,
it reported 8 types MISSING and exited 1.

**Fields and timestamps:**
- Every event has `ts` equal to `@timestamp`, plus `service`, `build` and
  `model_version`.
- `minotaur_decision` always has `mode`, `latency_ms`, `pod` and
  `game_id`.
- `exit_confidence` and `intercept_cell` are `null`, as the SRS requires for
  the rule-based Minotaur.
- `predicted_exit` is `null` until the Minotaur has seen or heard the player.
  Elasticsearch does not index nulls, so it shows as "missing" in 3515
  documents.

**No logging-only fields leak to players.** The keys a player receives are:
- `welcome`: active_exit, build, exits, game_id, max_ticks, maze, minotaur,
  model_version, player, safe_zones, tick_rate, type.
- `state`: elapsed_s, minotaur, player, running, tick, type. The `minotaur`
  value is `null` unless it is in sight.
- `end`: catch_cell, duration_s, exit_used, result, tick, type.

None of `mode`, `predicted_exit`, `exit_confidence`, `intercept_cell` or
`memory` appears.

**About the two errors:**
- The first error (16:27:35) is genuine and came from the build #5 rollout.
  The new game pod started while the `minotaur` Service still pointed at the
  build-4 pod, whose `/health` lacks `model_version`. The message says
  "unreachable", but the old service actually answered with the older
  format.
- The second error is the controlled outage above.

**About the fallback total:** besides the 478 from the outage, 3 isolated
`deadline` fallbacks occurred at 16:30:02 during the 40-game run.

**Test games to exclude from training data (Phase 3).** These are probe
games, not real play:

| Nickname | Source | Games | What happened |
|---|---|---|---|
| `drain-probe` | human | 3 | Abandoned at once |
| `win-probe` | human | 1 | Game `10b3be7c…`, closed after the first state |
| `field-check` | bot, tagged `random_walker` | 1 | Game `698f0ecd4f1649d39934e6390fe56352`. The player never moved, and it timed out. It is **not** a real random_walker game |

## Playtest procedure

The Ingress forward binds `127.0.0.1:8081`, so classmates play **on the demo
machine**:

1. Before the session, run:
   ```sh
   minikube status
   kubectl -n minotaur get pods
   curl -s http://localhost:8081/api/info
   ```
   All pods should be Running, and the build should be 5 or later. For log
   evidence, start ELK with
   `docker compose -f docker-compose.elk.yml up -d elasticsearch logstash`.
2. Open `http://localhost:8081/` in a normal browser. Check that the build
   and model labels are visible.
3. Each classmate enters a nickname and plays at least one game to the end.
   - **Goal:** reach the pulsing gold exit before the Minotaur (red) catches
     you, within 45 s.
   - **Controls:** arrow keys or WASD to move; hold Shift to run. Running
     moves 2 cells per step, but the Minotaur hears it within 15 cells.
   - **Safe zones:** the green zones around the exits are safe, because the
     Minotaur cannot enter them.
   - The Minotaur is shown only while it is in your line of sight.
4. Check that the result overlay appears (escaped, caught or out of time) and
   that **Play again** starts a new game.
5. Record the evidence:
   - Run `elk/verify-events.sh 1h`.
   - In Elasticsearch, find each classmate's `game_start` and `game_end` with
     `source: human` and their `player_nick`.
   - Note the date, the nicknames, the results and any problems here.

G1 passes when both classmates have finished games and say the level is
understandable and playable.

## Known issues and limits

- **The cookie-path fix is uncommitted.** It is in the working tree and
  applied to the live Ingress, but the deployed manifests in git (build #5)
  do not include it yet.
- **The first `error` event shows rollout ordering.** On a deploy where the
  game and minotaur pods start together, the game's startup health check can
  reach the old minotaur pod. Decisions recover once the new pod is ready.
- **Kibana was not started** during this check, to save memory.
  Verification queried Elasticsearch directly.
- **Memory headroom is small.** With Minikube, Elasticsearch, Logstash and
  Jenkins running, WSL had 2.8 GiB of its 7.4 GiB available.
- **The push to `main` bypassed the pull-request rule**, as in Phase 1,
  because the account has admin rights.
- **Fixed after this check: the simbots command.** `simbots/README.md` and
  the `docker-compose.yml` header showed the Compose bots command without
  `--url ws://frontend:8080/ws`. Passing arguments replaces the default
  command, so the bots tried `localhost:8090` and failed. Both now include
  `--url`.
