"""Offline NFR-04 experiment: does the game's unmodified MinotaurClient spread
decisions evenly over minotaur pods when the balancer works per CONNECTION
(kube-proxy) versus per REQUEST (ingress-nginx)?

Nothing here touches the cluster or the repository. The client is imported
from game/app/decider.py as is. Backends are stand-ins that only count
requests and burn a fixed service time; the decision bodies are dummies, so
every outcome is an `error` fallback, which does not change the HTTP traffic.

usage (from game/, with its venv, so app.decider is the game's own client):
    cd game && PYTHONPATH=. .venv/bin/python ../ops/nfr04/balance_sim.py <conn|req> <steady|scaleup> [seconds]

Results of 2026-12-11: ops/out/nfr04-sim-20261211/results.jsonl, summarised in
docs/PHASE5_GATE.md (NFR-04).
"""

from __future__ import annotations

import asyncio
import itertools
import json
import random
import sys
import time

from app.decider import MinotaurClient

N_BACKENDS = 6
GAME_PODS = 2
GAMES_PER_POD = 20
TICK = 0.1  # tick_rate 10
SERVICE_MS = 1.0
BASE_PORT = 19100
LB_PORT = 19090

counts: dict[int, int] = {}
window_counts: dict[int, int] = {}
window_open = False
active: list[int] = []
connections: dict[int, int] = {}


async def backend(idx: int) -> asyncio.AbstractServer:
    counts[idx] = window_counts[idx] = connections[idx] = 0

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        connections[idx] += 1
        try:
            while True:
                head = await reader.readuntil(b"\r\n\r\n")
                length = 0
                for line in head.split(b"\r\n"):
                    if line.lower().startswith(b"content-length:"):
                        length = int(line.split(b":")[1])
                if length:
                    await reader.readexactly(length)
                counts[idx] += 1
                if window_open:
                    window_counts[idx] += 1
                end = time.perf_counter() + SERVICE_MS / 1000
                while time.perf_counter() < end:
                    pass
                body = b'{"x":1}'
                writer.write(
                    b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: %d\r\n\r\n%s"
                    % (len(body), body)
                )
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    return await asyncio.start_server(handle, "127.0.0.1", BASE_PORT + idx)


async def pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    try:
        while data := await r.read(65536):
            w.write(data)
            await w.drain()
    except ConnectionError:
        pass
    finally:
        w.close()


async def conn_balancer() -> asyncio.AbstractServer:
    """kube-proxy (iptables mode): a random ready endpoint per new connection."""

    async def handle(cr: asyncio.StreamReader, cw: asyncio.StreamWriter) -> None:
        idx = random.choice(active)
        br, bw = await asyncio.open_connection("127.0.0.1", BASE_PORT + idx)
        await asyncio.gather(pipe(cr, bw), pipe(br, cw))

    return await asyncio.start_server(handle, "127.0.0.1", LB_PORT)


async def req_balancer() -> asyncio.AbstractServer:
    """ingress-nginx: round robin per request over upstream keep-alive connections."""
    rr = itertools.count()
    pools: dict[int, list] = {}

    async def upstream(idx: int):
        pool = pools.setdefault(idx, [])
        if pool:
            return pool.pop()
        return await asyncio.open_connection("127.0.0.1", BASE_PORT + idx)

    async def handle(cr: asyncio.StreamReader, cw: asyncio.StreamWriter) -> None:
        try:
            while True:
                head = await cr.readuntil(b"\r\n\r\n")
                length = 0
                for line in head.split(b"\r\n"):
                    if line.lower().startswith(b"content-length:"):
                        length = int(line.split(b":")[1])
                body = await cr.readexactly(length) if length else b""
                idx = active[next(rr) % len(active)]
                br, bw = await upstream(idx)
                bw.write(head + body)
                await bw.drain()
                rhead = await br.readuntil(b"\r\n\r\n")
                rlen = 0
                for line in rhead.split(b"\r\n"):
                    if line.lower().startswith(b"content-length:"):
                        rlen = int(line.split(b":")[1])
                rbody = await br.readexactly(rlen) if rlen else b""
                pools[idx].append((br, bw))
                cw.write(rhead + rbody)
                await cw.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            cw.close()

    return await asyncio.start_server(handle, "127.0.0.1", LB_PORT)


async def game(client: MinotaurClient, stop: float, phase: float) -> None:
    await asyncio.sleep(phase)
    nxt = time.perf_counter()
    while time.perf_counter() < stop:
        await client.decide({"tick": 1})
        nxt += TICK
        await asyncio.sleep(max(0.0, nxt - time.perf_counter()))


async def main(mode: str, scenario: str, seconds: float) -> None:
    global window_open
    random.seed(7)
    servers = [await backend(i) for i in range(N_BACKENDS)]
    active[:] = list(range(N_BACKENDS)) if scenario == "steady" else [0, 1]
    lb = await (conn_balancer() if mode == "conn" else req_balancer())
    clients = [MinotaurClient(f"http://127.0.0.1:{LB_PORT}", deadline=0.05) for _ in range(GAME_PODS)]
    stop = time.perf_counter() + seconds
    tasks = [asyncio.create_task(game(c, stop, random.random() * TICK)) for c in clients for _ in range(GAMES_PER_POD)]
    if scenario == "scaleup":
        await asyncio.sleep(seconds / 3)
        active[:] = list(range(N_BACKENDS))  # the HPA's new pods become Ready endpoints
    await asyncio.sleep(seconds / 3 if scenario == "scaleup" else seconds / 6)
    window_open = True  # steady window: all six endpoints ready for a while
    await asyncio.gather(*tasks)
    for c in clients:
        await c.aclose()
    lb.close()
    for s in servers:
        s.close()
    total = sum(window_counts.values())
    mean = total / N_BACKENDS
    dev = {i: round(100 * (n - mean) / mean, 1) for i, n in window_counts.items()}
    print(
        json.dumps(
            {
                "mode": mode,
                "scenario": scenario,
                "seconds": seconds,
                "steady_window_requests_per_backend": window_counts,
                "deviation_pct": dev,
                "max_abs_deviation_pct": max(abs(v) for v in dev.values()),
                "within_20pct": all(abs(v) <= 20 for v in dev.values()),
                "backend_connections_opened": connections,
            }
        )
    )


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 30))
