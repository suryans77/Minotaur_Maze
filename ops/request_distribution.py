#!/usr/bin/env python3
"""Per-pod request distribution and latency of the minotaur Service (NFR-04, NFR-02).

    ops/request_distribution.py --namespace minotaur --since 10m      # live: kubectl logs
    ops/request_distribution.py --from-dir out/logs                   # saved: <pod>.log files

Counts the ``http_request`` events (SRS Appendix B) each minotaur pod logged
for ``POST /decide`` and checks NFR-04: every pod that served the window
handled within +-20 % of the mean share. Prints p50/p95/p99/max of the
server-side ``latency_ms`` per pod and overall. Standard library only.

The verdict compares every pod's total over the window. A pod the HPA added
halfway through serves less by construction, so over a load run that
includes a scale-up the totals measure how long each pod existed as well as
the balancer. ``--intervals SECONDS`` adds a second view: the window is cut
into slices, and each slice compares the pods that served from before it
began until after it ended. That shows the balancer at every moment of the
run, start-up and scale-down included. ``--pods`` restricts the check to
named pods; ``--min-requests`` drops pods with too few requests to judge
(listed, never silently).

Exit status: 0 if the balance check passes, 1 if it fails, 2 if there is
nothing to judge.
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import subprocess
import sys
from collections.abc import Iterable, Mapping
from datetime import datetime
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
    return [latency for _, latency in decide_events(lines, path, after, before)]


def epoch(ts: str) -> float:
    """Seconds since the epoch of an event ``ts`` such as 2026-12-11T16:32:37.834Z."""
    return datetime.fromisoformat(ts).timestamp()  # Python >= 3.11 reads the Z


def decide_events(
    lines: Iterable[str], path: str = "/decide", after: str | None = None, before: str | None = None
) -> list[tuple[str, float]]:
    """(ts, latency_ms) of every ``http_request`` event for ``POST <path>``, as decide_latencies."""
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
            out.append((str(event.get("ts", "")), float(event["latency_ms"])))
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


def interval_balance(
    times: Mapping[str, list[float]], width: float, tolerance: float = TOLERANCE, min_mean: float = 50
) -> dict:
    """NFR-04 per slice of ``width`` seconds over the whole span of ``times``.

    ``times`` maps each pod to the sorted epoch seconds of its requests. A
    slice compares only the pods that served before it began and after it
    ended, so a pod that joined or left inside the slice is not counted
    against the others. Slices with fewer than two such pods, or fewer than
    ``min_mean`` requests per pod (the start and the tail of a run, where a
    few requests swing the percentages), are counted as skipped.
    """
    spans = {pod: t for pod, t in times.items() if t}
    if not spans:
        return {"passed": None, "reason": "no requests", "judged": 0, "skipped": 0, "slices": []}
    start = min(t[0] for t in spans.values())
    end = max(t[-1] for t in spans.values())
    slices, worst = [], None
    k = 0
    while start + k * width < end:
        a, b = start + k * width, start + (k + 1) * width
        k += 1
        pods = sorted(pod for pod, t in spans.items() if t[0] <= a and t[-1] >= b)
        counts = {pod: bisect.bisect_left(spans[pod], b) - bisect.bisect_left(spans[pod], a) for pod in pods}
        mean = sum(counts.values()) / len(counts) if counts else 0
        entry = {"offset_s": round(a - start, 3), "pods": len(pods), "mean": round(mean, 1)}
        if len(pods) < 2 or mean < min_mean:
            entry["judged"] = False
        else:
            deviation = {pod: (n - mean) / mean for pod, n in counts.items()}
            pod = max(deviation, key=lambda p: abs(deviation[p]))
            entry.update(judged=True, worst_pod=pod, worst=round(deviation[pod], 4))
            if worst is None or abs(entry["worst"]) > abs(worst["worst"]):
                worst = entry
        slices.append(entry)
    judged = [s for s in slices if s["judged"]]
    if not judged:
        return {"passed": None, "reason": "no slice to judge", "judged": 0, "skipped": len(slices), "slices": slices}
    return {
        "passed": all(abs(s["worst"]) <= tolerance for s in judged),
        "reason": (
            f"worst slice +{worst['offset_s']:.0f}s ({worst['pods']} pods): {worst['worst_pod']} "
            f"{worst['worst']:+.1%} of the mean {worst['mean']:.1f} (limit +-{tolerance:.0%})"
        ),
        "judged": len(judged),
        "skipped": len(slices) - len(judged),
        "slices": slices,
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
    parser.add_argument("--intervals", type=float, metavar="SECONDS", help="also judge each slice of this width")
    parser.add_argument("--json-out", type=Path, help="also write the result as JSON")
    args = parser.parse_args(argv)

    logs = (
        dir_logs(args.from_dir, args.pods)
        if args.from_dir
        else kubectl_logs(args.namespace, args.selector, args.since, args.pods)
    )
    events = {pod: decide_events(lines, after=args.after, before=args.before) for pod, lines in logs.items()}
    per_pod = {pod: [latency for _, latency in e] for pod, e in events.items()}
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
    slices = None
    if args.intervals:
        times = {pod: sorted(epoch(ts) for ts, _ in e if ts) for pod, e in events.items()}
        slices = interval_balance(times, args.intervals, args.tolerance)
        status = {True: "PASS", False: "FAIL", None: "N/A"}[slices["passed"]]
        print(
            f"per {args.intervals:g} s slice: {status}: {slices['reason']}; "
            f"{slices['judged']} slices judged, {slices['skipped']} skipped (start, tail, < 2 pods)"
        )

    if args.json_out:
        args.json_out.write_text(
            json.dumps(
                {
                    "per_pod": {pod: stats(v) for pod, v in per_pod.items()},
                    "overall": s,
                    "balance": verdict,
                    "intervals": slices,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return {True: 0, False: 1, None: 2}[verdict["passed"]]


if __name__ == "__main__":
    sys.exit(main())
