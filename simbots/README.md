# simbots: the four sim bots

Scripted players that use the same WebSocket protocol as the browser (SRS
Appendix E) and see only what a human sees (FR-M-06). Bot games are tagged
`source: bot` and `bot_style` by the server.

| Style | Kind | Plays |
|---|---|---|
| `exit_rusher` | purposeful | shortest route to the active exit, running on straight stretches |
| `backtracker` | purposeful | heads for the active exit; turns back from a close Minotaur, then re-routes around it |
| `right_turner` | aimless | follows the right-hand wall |
| `random_walker` | aimless | random choice at each junction |

```sh
cd simbots && uv sync
uv run python -m simbots.run --url ws://localhost:8090/ws --games-per-style 25 --concurrency 8
uv run pytest && uv run ruff check .
```

Under Compose:
`docker compose --profile bots run --rm simbots --url ws://frontend:8080/ws --games-per-style 25`.
Arguments replace the default command, so `--url` must be given again.
The pipeline's integration test runs one game per style and requires every one
to complete (`--require-complete`).

## Dataset generation (Phase 3)

`simbots.datagen` plays the cold-start dataset against the `game-datagen`
server (`k8s/datagen.yaml`, `GAME_TIME_SCALE=4`) and checks every game in
Elasticsearch. It is run by the manual `Jenkinsfile.datagen` job, never on a
push; `datasets/README.md` describes the runs and how to query the training set.

```sh
# from the repository root; the image's entrypoint is python -m simbots.datagen
docker build -f simbots/Dockerfile --target datagen -t minotaur-datagen .
docker run --rm --network minikube -e ELASTIC_PASSWORD -e ES_URL=http://host.docker.internal:9200 \
  -v "$PWD/datasets/runs:/opt/minotaur/datasets/runs" minotaur-datagen \
  play --run-id p3-purposeful --url ws://$(minikube ip):30800/ws \
  --styles exit_rusher,backtracker --games-per-style 160 --seed 10000 --time-scale 4
# then: verify --run-id p3-purposeful   report --run-id p3-purposeful   query --runs p3-purposeful
```

* **play** runs the plan (styles × games, seeds `seed + i`) in batches of
  `--batch-size` with at most `--concurrency` games at once, pausing between
  batches and whenever Elasticsearch's heap or indexing pressure is high. Every
  attempt is recorded in `datasets/runs/<run-id>.json`; re-running the same
  run id resumes it, playing only the games still missing, and refuses a
  changed plan. It exits 1 if any game is still missing after `--max-attempts`.
* **verify** waits for each game's events and validates them
  (`simbots/simbots/dataset.py`): one `game_start` and one terminal
  `game_end` with the same `game_id`, `source: bot` and the right
  `bot_style` on every event, contiguous ticks, a legal path, `duration_s` =
  ticks / 10, an ending that matches the path, ten `prediction_outcome`
  events, no duplicate documents, no late inputs, and not excluded
  (`datasets/exclusions.json`). It exits 1 if any game is invalid.
* **Late inputs.** The client checks each state against the keys it held. A
  move that does not match means the key arrived after the tick, and the game
  counts as invalid, so acceleration can never change how a bot played.
* **query** prints the Elasticsearch query for the training set: purposeful
  styles only, validated game ids only, exclusions removed.
