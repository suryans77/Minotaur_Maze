#!/usr/bin/env python3
"""Per-pod request distribution and latency of the minotaur Service (NFR-04, NFR-02).

    ops/request_distribution.py --namespace minotaur --since 10m      # live: kubectl logs
    ops/request_distribution.py --from-dir out/logs                   # saved: <pod>.log files

Counts the ``http_request`` events (SRS Appendix B) each minotaur pod logged
for ``POST /decide`` and checks NFR-04: every pod that served the window
handled within +-20 % of the mean share. Prints p50/p95/p99/max of the
server-side ``latency_ms`` per pod and overall. Standard library only.

Only pods that were Ready for the whole window should be compared: a pod the
HPA added halfway through serves less by construction. ``--pods`` restricts
the check to named pods; ``--min-requests`` drops pods with too few requests
to judge (listed, never silently).

Exit status: 0 if the balance check passes, 1 if it fails, 2 if there is
nothing to judge.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

TOLERANCE = 0.20  # NFR-04: within +-20 % of the even share


def percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0..100) of ``values``; None when empty."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


def decide_latencies(
    lines: Iterable[str], path: str = "/decide", after: str | None = None, before: str | None = None
) -> list[float]:
    """latency_ms of every ``http_request`` event for ``POST <path>`` in a pod's log.

    ``after`` / ``before`` keep only events whose ``ts`` (ISO 8601 UTC, as
    every event carries it) falls in [after, before): ISO strings in one
    format compare in time order.
    """
    out = []
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if (
            event.get("event") == "http_request"
            and event.get("method") == "POST"
            and event.get("path") == path
            and isinstance(event.get("latency_ms"), (int, float))
            and (after is None or str(event.get("ts", "")) >= after)
            and (before is None or str(event.get("ts", "")) < before)
        ):
            out.append(float(event["latency_ms"]))
    return out


def stats(values: list[float]) -> dict:
    return {
        "requests": len(values),
        "p50_ms": percentile(values, 50),
        "p95_ms": percentile(values, 95),
        "p99_ms": percentile(values, 99),
        "max_ms": max(values) if values else None,
    }


def balance(per_pod: Mapping[str, list[float]], tolerance: float = TOLERANCE, min_requests: int = 1) -> dict:
    """NFR-04 verdict over the pods with at least ``min_requests`` requests."""
    judged = {pod: len(v) for pod, v in per_pod.items() if len(v) >= min_requests}
    skipped = sorted(pod for pod in per_pod if pod not in judged)
    if len(judged) < 2:
        return {
            "passed": None,
            "reason": f"{len(judged)} pod(s) with >= {min_requests} requests: nothing to compare",
            "pods": judged,
            "skipped": skipped,
        }
    mean = sum(judged.values()) / len(judged)
    if mean == 0:
        return {
            "passed": None,
            "reason": "no requests in the window: nothing to compare",
            "pods": judged,
            "skipped": skipped,
        }
    deviation = {pod: (n - mean) / mean for pod, n in judged.items()}
    worst = max(deviation, key=lambda pod: abs(deviation[pod]))
    passed = all(abs(d) <= tolerance for d in deviation.values())
    return {
        "passed": passed,
        "reason": f"worst pod {worst}: {deviation[worst]:+.1%} of the mean {mean:.1f} (limit +-{tolerance:.0%})",
        "mean": mean,
        "deviation": {pod: round(d, 4) for pod, d in deviation.items()},
        "pods": judged,
        "skipped": skipped,
    }


def kubectl_logs(namespace: str, selector: str, since: str | None, pods: list[str] | None) -> dict[str, list[str]]:
    if not pods:
        names = subprocess.run(
            ["kubectl", "-n", namespace, "get", "pods", "-l", selector, "-o", "jsonpath={.items[*].metadata.name}"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.split()
    else:
        names = pods
    logs = {}
    for name in names:
        cmd = ["kubectl", "-n", namespace, "logs", name]
        if since:
            cmd.append(f"--since={since}")
        logs[name] = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.splitlines()
    return logs


def dir_logs(directory: Path, pods: list[str] | None) -> dict[str, list[str]]:
    logs = {}
    for file in sorted(directory.glob("*.log")):
        if pods and file.stem not in pods:
            continue
        logs[file.stem] = file.read_text(encoding="utf-8", errors="replace").splitlines()
    return logs


def fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--from-dir", type=Path, help="read <pod>.log files instead of kubectl logs")
    parser.add_argument("--namespace", default="minotaur")
    parser.add_argument("--selector", default="app.kubernetes.io/name=minotaur")
    parser.add_argument("--since", help="kubectl logs --since (e.g. 10m)")
    parser.add_argument("--pods", nargs="*", help="only these pods")
    parser.add_argument("--after", help="only events with ts >= this ISO time (e.g. 2026-12-11T10:00:00)")
    parser.add_argument("--before", help="only events with ts < this ISO time")
    parser.add_argument("--min-requests", type=int, default=1)
    parser.add_argument("--tolerance", type=float, default=TOLERANCE)
    parser.add_argument("--json-out", type=Path, help="also write the result as JSON")
    args = parser.parse_args(argv)

    logs = (
        dir_logs(args.from_dir, args.pods)
        if args.from_dir
        else kubectl_logs(args.namespace, args.selector, args.since, args.pods)
    )
    per_pod = {pod: decide_latencies(lines, after=args.after, before=args.before) for pod, lines in logs.items()}
    everything = [v for values in per_pod.values() for v in values]
    if not everything:
        print("no POST /decide http_request events found", file=sys.stderr)
        return 2

    verdict = balance(per_pod, args.tolerance, args.min_requests)
    total = len(everything)
    print(f"{'pod':<40} {'requests':>8} {'share':>7} {'p50':>7} {'p95':>7} {'p99':>7} {'max':>8}")
    for pod, values in sorted(per_pod.items()):
        s = stats(values)
        print(
            f"{pod:<40} {s['requests']:>8} {s['requests'] / total:>7.1%} {fmt(s['p50_ms']):>7} "
            f"{fmt(s['p95_ms']):>7} {fmt(s['p99_ms']):>7} {fmt(s['max_ms']):>8}"
        )
    s = stats(everything)
    print(
        f"{'all pods':<40} {total:>8} {'':>7} {fmt(s['p50_ms']):>7} {fmt(s['p95_ms']):>7} "
        f"{fmt(s['p99_ms']):>7} {fmt(s['max_ms']):>8}"
    )
    status = {True: "PASS", False: "FAIL", None: "N/A"}[verdict["passed"]]
    print(f"NFR-04 balance: {status}: {verdict['reason']}")
    if verdict["skipped"]:
        print(f"not judged (< {args.min_requests} requests): {', '.join(verdict['skipped'])}")

    if args.json_out:
        args.json_out.write_text(
            json.dumps(
                {
                    "per_pod": {pod: stats(v) for pod, v in per_pod.items()},
                    "overall": s,
                    "balance": verdict,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return {True: 0, False: 1, None: 2}[verdict["passed"]]


if __name__ == "__main__":
    sys.exit(main())
