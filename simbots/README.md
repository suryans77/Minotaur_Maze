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
