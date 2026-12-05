# game: Minotaur Maze game server

The authoritative game (SRS §2.4, §3): a FastAPI service that runs each game at
10 ticks per second over a WebSocket, asks the minotaur service for one decision
per tick, and falls back to the same rule-based policy when it cannot (FR-M-22).
Clients send only the keys they hold; the server decides every outcome.

Shared code (level, movement, perception, the rule-based Minotaur, the event
envelope) lives in [`../mazecore`](../mazecore), a path dependency.

## Run

```sh
cd game
uv sync
MINOTAUR_URL=http://127.0.0.1:8001 uv run python -m app.serve   # http://127.0.0.1:8000
```

The whole application (frontend, game, minotaur, bots) runs with Docker Compose
from the repository root: see [`../docker-compose.yml`](../docker-compose.yml).

## Test

```sh
cd game
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

## Endpoints

| Endpoint | Behaviour |
|---|---|
| `WS /ws` | One connection plays one game: the protocol in SRS Appendix E |
| `GET /api/info` | `service`, `build`, `commit`, `model_version` (logged) |
| `GET /health` | Liveness (not logged) |
| `GET /ready` | Readiness; 503 while draining (not logged) |
| `POST /internal/drain`, `GET /internal/games` | Loopback only; the pod's preStop hook (`python -m app.drain`, FR-D-18) |
| `GET /` | The Phase 1 build page, kept as a direct check of this service |

## Layout

```text
game/app/
├── main.py      # app factory, routes, lifespan
├── serve.py     # production entry point: uvicorn that abandons games cleanly on SIGTERM
├── runtime.py   # per-connection WebSocket handling and the 10 Hz tick loop; drain state
├── session.py   # one game: starts, decisions and fallback, ticks, endings, events
├── protocol.py  # client message parsing, held keys and taps, rate limits
├── decider.py   # client for the minotaur decision API (50 ms deadline)
├── rules.py     # the tick rules and the Minotaur speed schedule
├── drain.py     # preStop hook
└── placeholder.py
```
