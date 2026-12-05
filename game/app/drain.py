"""The game pod's ``preStop`` hook: ``python -m app.drain`` (SRS FR-D-18).

Kubernetes runs this inside the pod before it sends SIGTERM. It tells the
server to stop accepting new games (a ``start`` is then refused with close
code 1013, and ``/ready`` turns 503), then waits until every game in progress
has ended on its own, or until ``DRAIN_TIMEOUT_SECONDS`` (default 50) has
passed. Only then does SIGTERM arrive; a game still running after that is
ended as ``abandoned`` by ``app.serve``.

The game time limit (``game.max_duration_seconds``, FR-G-18) is kept at least
10 s shorter than the pod's 60 s grace period, so a game that started just
before the drain still finishes inside it.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request

BASE = f"http://127.0.0.1:{os.environ.get('PORT', '8000')}"


def _call(method: str, path: str) -> dict:
    request = urllib.request.Request(BASE + path, method=method)
    with urllib.request.urlopen(request, timeout=2) as response:
        return json.loads(response.read())


def drain(timeout: float, poll: float = 0.5) -> int:
    """Drain, wait, and return how many games were still running at the end."""
    active = _call("POST", "/internal/drain")["active_games"]
    deadline = time.monotonic() + timeout
    while active and time.monotonic() < deadline:
        time.sleep(poll)
        active = _call("GET", "/internal/games")["active_games"]
    return active


def main() -> int:
    timeout = float(os.environ.get("DRAIN_TIMEOUT_SECONDS", "50"))
    try:
        left = drain(timeout)
    except Exception as exc:  # never block termination on a broken hook
        print(f"drain failed: {exc}", file=sys.stderr)
        return 0
    print(f"drained; {left} game(s) still running", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
