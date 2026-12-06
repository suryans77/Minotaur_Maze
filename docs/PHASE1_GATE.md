# Phase 1 gate review

Status of the Phase 1 ("Walking skeleton") exit gate in
[`BUILD_PLAN.md`](BUILD_PLAN.md), checked on **2026-12-01** on the demo machine
(WSL2 Ubuntu, Minikube, Jenkins as a host service), up to commit `983343e`.

**Phase 1 is complete.** All five exit-gate items passed on real Jenkins
builds of the `minotaur-maze` job, triggered by pushes to `main` through the
GitHub webhook.

## Exit gate

| # | Gate item | Status | Evidence on 2026-12-01 |
|---|---|---|---|
| G1 | Changing the placeholder's text and pushing updates the page on refresh, with the new build number, with no manual step | **Passed** | Commit `4b8c181` changed `PLACEHOLDER_TEXT`. The push started build #2 ("Started by GitHub push"). `http://localhost:8081/` went from "…under construction." / build 1 to "…under construction — deployed by Jenkins." / build 2, commit `4b8c181efecd` |
| G2 | A deliberately failing test stops the pipeline before Docker Hub | **Passed** | Commit `70e9740` added `test_deliberate_failure`. Build #3 failed in *Verify → Test game* (`1 failed, 284 passed`). *Build images*, *Push*, *Deploy* and *Smoke test* were skipped. Docker Hub tags stayed at `1, 2`; the cluster stayed on `:2`. The revert `983343e` started build #4, which succeeded |
| G3 | Images tagged with the build number appear on Docker Hub | **Passed** | `suryans77/game` and `suryans77/minotaur` (both public) have tags `1`, `2`, `4`, each pushed with a digest in the build log. No `latest` tag exists; tag `3` was never pushed (G2) |
| G4 | The placeholder's log events appear in Kibana within a minute | **Passed** | A request to the build #4 pod was indexed in `minotaur-game-2026.12.01` **18 s** later (`service: game`, `build: "4"`, `event: http_request`); the same check for build #1 took 17 s. Checked by querying the `minotaur-*` indices that Kibana's data view reads, not by opening the Kibana UI |
| G5 | The full pipeline run completes in under 5 minutes | **Passed** | Successful builds took **68 s, 68 s, 55 s**; the failing build stopped after 18 s. From `git push` until the page showed the new build: 69 s |

## Builds of `minotaur-maze`

| Build | Trigger | Commit | Result | Duration | Deployed |
|---|---|---|---|---|---|
| #1 | Build Now (first run) | `a46d979` | SUCCESS | 68 s | `game:1`, `minotaur:1` |
| #2 | GitHub push | `4b8c181` | SUCCESS | 68 s | `game:2`, `minotaur:2` |
| #3 | GitHub push | `70e9740` | FAILURE (Test game) | 18 s | nothing; cluster stayed on `:2` |
| #4 | GitHub push | `983343e` | SUCCESS | 55 s | `game:4`, `minotaur:4` |

In build #1 the test step was served from the Docker build cache, because the
same sources had already been tested locally. Builds #2 to #4 ran the suites
fresh (284 game tests).

## The pipeline

[`Jenkinsfile`](../Jenkinsfile), job `minotaur-maze` ("Pipeline script from
SCM", branch `*/main`, GitHub hook trigger):

1. **Checkout.**
2. **Verify**, in parallel with fail-fast: gitleaks over the full history;
   `game` tests and ruff; `minotaur` tests and ruff. These run in each
   Dockerfile's `test` stage.
3. **Build images** `suryans77/game:<build>` and `suryans77/minotaur:<build>`,
   with the build number and commit baked in.
4. **Push** to Docker Hub. The token comes from the Jenkins credential
   `dockerhub-creds`, and the login uses a temporary Docker config that is
   deleted afterwards.
5. **Deploy** with `ansible/deploy.yml`, which waits for both rollouts and
   checks the running images.
6. **Smoke test** `http://localhost:8081/` for the expected build number.
7. On failure, cluster state is printed; local image tags are always removed.

## Re-running the checks

**G1, G2, G5:** push to `main`, then read the build in Jenkins (stage view and
duration), or from the shell:

```sh
B=/var/lib/jenkins/jobs/minotaur-maze/builds/<N>
grep -m1 -oE '<duration>[0-9]*' $B/build.xml          # milliseconds
grep -aE 'passed|failed|skipped due to|Smoke test|Finished:' $B/log
curl -s http://localhost:8081/ | grep -E 'id="(build|commit)"'
```

**G3:**

```sh
for r in game minotaur; do
  curl -s "https://hub.docker.com/v2/repositories/suryans77/$r/tags?page_size=20" \
    | python3 -c 'import json,sys; print(sorted(t["name"] for t in json.load(sys.stdin)["results"]))'
done
```

**G4:** request a unique path, then look for it in Kibana Discover
(`minotaur-*`, field `path`) or in Elasticsearch:

```sh
curl -s -o /dev/null http://localhost:8081/gate4-$(date +%s)   # 404 is expected
# Kibana Discover: path : "/gate4-*"  — should appear within a minute
```

## Known issues

- **ELK does not start by itself.** After a Docker restart, Elasticsearch,
  Logstash and Kibana stay stopped. On 2026-12-01 they had been killed
  (exit 137) and were started again with
  `docker start minotaur-elasticsearch minotaur-logstash minotaur-kibana`.
  Check this before relying on G4.
- **Pushes to `main` bypass the pull-request rule.** GitHub reports
  "Bypassed rule violations for refs/heads/main: Changes must be made through
  a pull request" because the pushing account has admin rights. The gate
  pushes went straight to `main`. Use pull requests from here on if the rule
  should hold.
- **Memory headroom is small.** With everything running, WSL had 7.4 GiB in
  total and 2.2 GiB available.

## Checklist

- [x] G1 Text change pushed → page shows new text and build number, no manual step (build #2)
- [x] G2 Failing test stops before Docker Hub (build #3), then reverted (build #4)
- [x] G3 Build-number tags on Docker Hub for both images
- [x] G4 Log events searchable within a minute (17–18 s)
- [x] G5 Full pipeline under 5 minutes (55–68 s)
