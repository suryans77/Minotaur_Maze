# mazecore: shared core

One implementation of everything the game server, the minotaur service and the
sim bots must agree on (SRS Appendix A). Each depends on it through a uv path
dependency and copies it into its image.

| Module | What |
|---|---|
| `maze.py`, `graph.py` | Loading and validating `levels/maze.json` with the `level` settings (FR-G-01/02/03/05/17) |
| `settings.py` | The rule settings in `config/game.yaml` (strict: unknown keys fail) |
| `movement.py`, `perception.py` | Movement legality, line of sight, hearing |
| `spawn.py` | Minotaur start cells (FR-G-20) |
| `policy.py` | The rule-based Minotaur: chase, hunt, patrol; the FR-M-19 baseline and FR-M-22 fallback |
| `decision_api.py` | The Appendix D request/response schema, strict |
| `confighash.py` | The gameplay configuration fingerprint (`config_hash`) |
| `eventlog.py`, `buildinfo.py` | The Appendix B event envelope |
| `testing.py` | The toy maze used by every test suite |

```sh
cd mazecore
uv sync
uv run pytest && uv run ruff check .
uv run python -m mazecore.maze                    # validate the level, print its properties
uv run python -m tools.generate_maze --check      # the committed maze matches its seed
```
