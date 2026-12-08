"""HTTP load test of one minotaur pod for the latency gate (FR-M-12).

The load is shaped like the real one (SRS Appendix D, NFR-01): each
concurrent **game** sends one decision per tick at the configured tick rate,
waits for the answer, then waits for its next tick. ``games`` such loops run
at once on their own keep-alive connections. NFR-01 asks for p95 under 20 ms
at 40 concurrent games across the minotaur pods the HPA runs (2-10, at least
6 in the load test, SRS 9); the gate puts one candidate pod, under its
Kubernetes CPU and memory limits, under its share of that load
(``gates.latency.games`` in ``model/config.yaml``).

The requests are real decision requests recorded from the candidate's own
simulated games (``harness.InProcessDecider(record=True)``), replayed in
order, so the service sees growing memories with the ML track, sightings,
noises, chase, hunt and patrol. Each game loop starts at a different point
of the recording. The ``config_hash`` is replaced with the service's.

The time measured is the client's full round trip (HTTP, validation,
decision, logging; not connecting), which is at least the service's own
decision time: if this p95 is under the limit, the service's is too.

Every request must be answered 200 with the expected model version; any
other answer is a failure and fails the gate.
"""

from __future__ import annotations

import http.client
import json
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass
class LoadResult:
    latencies_ms: list[float] = field(default_factory=list)
    failures: int = 0
    versions: set[str] = field(default_factory=set)
    first_failure: str | None = None
    seconds: float = 0.0
    late_ticks: int = 0  # answers slower than a whole tick: the game would have fallen behind


def _connection(url: str, timeout: float) -> http.client.HTTPConnection:
    parts = urlsplit(url)
    return http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=timeout)


def health(url: str, timeout: float = 5.0) -> dict:
    conn = _connection(url, timeout)
    try:
        conn.request("GET", "/health")
        response = conn.getresponse()
        body = response.read()
        if response.status != 200:
            raise RuntimeError(f"{url}/health answered {response.status}")
        return json.loads(body)
    finally:
        conn.close()


def wait_healthy(url: str, seconds: float) -> dict:
    """``/health`` once the service answers it, trying for up to ``seconds``."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            return health(url)
        except (OSError, RuntimeError, http.client.HTTPException):
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)


def run(
    url: str,
    bodies: Sequence[dict],
    *,
    requests: int,
    games: int,
    tick_rate: float,
    expect_version: str | None = None,
    timeout: float = 5.0,
) -> LoadResult:
    """``requests`` decisions in total from ``games`` paced game loops."""
    if not bodies:
        raise ValueError("no recorded requests to replay")
    if games < 1 or tick_rate <= 0:
        raise ValueError("need at least one game and a positive tick rate")
    service_hash = health(url, timeout)["config_hash"]
    payloads = [json.dumps({**b, "config_hash": service_hash}, separators=(",", ":")).encode() for b in bodies]
    tick = 1.0 / tick_rate
    result = LoadResult()
    lock = threading.Lock()
    shares = [requests // games + (1 if k < requests % games else 0) for k in range(games)]

    def game_loop(k: int, count: int) -> None:
        conn = _connection(url, timeout)
        local: list[float] = []
        offset = k * len(payloads) // games
        next_tick = time.perf_counter() + k * tick / games  # games are not in lockstep
        try:
            for i in range(count):
                delay = next_tick - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
                next_tick += tick
                started = time.perf_counter()
                status, version, body = None, None, b""
                try:
                    conn.request(
                        "POST", "/decide", payloads[(offset + i) % len(payloads)], {"Content-Type": "application/json"}
                    )
                    response = conn.getresponse()
                    body = response.read()
                    status = response.status
                    elapsed = (time.perf_counter() - started) * 1000
                    version = json.loads(body).get("model_version") if status == 200 else None
                    ok = status == 200 and (expect_version is None or version == expect_version)
                except (OSError, http.client.HTTPException, ValueError) as exc:
                    conn.close()
                    conn = _connection(url, timeout)
                    ok, body = False, repr(exc).encode()
                with lock:
                    if ok:
                        local.append(elapsed)
                        result.versions.add(version)
                        if elapsed > tick * 1000:
                            result.late_ticks += 1
                    else:
                        result.failures += 1
                        if result.first_failure is None:
                            result.first_failure = (
                                f"{status or 'no response'}: {body[:200]!r} (model_version {version!r})"
                            )
        finally:
            conn.close()
            with lock:
                result.latencies_ms.extend(local)

    started = time.perf_counter()
    threads = [threading.Thread(target=game_loop, args=(k, n), daemon=True) for k, n in enumerate(shares)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    result.seconds = round(time.perf_counter() - started, 2)
    return result
