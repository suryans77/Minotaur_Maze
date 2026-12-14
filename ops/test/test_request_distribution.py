"""Tests for ops/request_distribution.py (run: python3 -m pytest ops/test)."""

from __future__ import annotations

import json
import sys
from datetime import UTC
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import request_distribution as rd


def event(path="/decide", method="POST", latency=1.0, name="http_request"):
    return json.dumps({"event": name, "method": method, "path": path, "status": 200, "latency_ms": latency})


def test_percentile_nearest_rank():
    values = [float(v) for v in range(1, 101)]
    assert rd.percentile(values, 50) == 50
    assert rd.percentile(values, 95) == 95
    assert rd.percentile(values, 99) == 99
    assert rd.percentile(values, 100) == 100
    assert rd.percentile([7.0], 95) == 7.0
    assert rd.percentile([], 50) is None


def test_only_post_decide_http_requests_count():
    lines = [
        event(latency=2.0),
        event(path="/health", method="GET"),
        event(name="minotaur_decision"),
        "not json",
        "{broken",
        json.dumps({"event": "http_request", "method": "POST", "path": "/decide"}),  # no latency
        event(latency=3.5),
    ]
    assert rd.decide_latencies(lines) == [2.0, 3.5]


def test_time_window_filters_on_ts():
    def at(ts, latency):
        return json.dumps(
            {
                "ts": ts,
                "event": "http_request",
                "method": "POST",
                "path": "/decide",
                "status": 200,
                "latency_ms": latency,
            }
        )

    lines = [at("2026-12-11T10:00:00.000Z", 1), at("2026-12-11T10:01:00.000Z", 2), at("2026-12-11T10:02:00.000Z", 3)]
    assert rd.decide_latencies(lines, after="2026-12-11T10:01:00") == [2.0, 3.0]
    assert rd.decide_latencies(lines, after="2026-12-11T10:00:30", before="2026-12-11T10:02:00") == [2.0]


def test_balance_within_tolerance_passes():
    verdict = rd.balance({"a": [1.0] * 110, "b": [1.0] * 90})
    assert verdict["passed"] is True
    assert verdict["deviation"] == {"a": 0.1, "b": -0.1}


def test_balance_outside_tolerance_fails():
    verdict = rd.balance({"a": [1.0] * 130, "b": [1.0] * 70})
    assert verdict["passed"] is False
    assert "+30.0%" in verdict["reason"] or "-30.0%" in verdict["reason"]


def test_exactly_twenty_percent_passes():
    assert rd.balance({"a": [1.0] * 120, "b": [1.0] * 80})["passed"] is True


def test_pods_below_min_requests_are_listed_not_judged():
    verdict = rd.balance({"a": [1.0] * 100, "b": [1.0] * 100, "new": [1.0] * 3}, min_requests=10)
    assert verdict["passed"] is True
    assert verdict["skipped"] == ["new"]


def test_one_pod_cannot_be_judged():
    assert rd.balance({"a": [1.0] * 100})["passed"] is None


def test_main_reads_saved_logs(tmp_path, capsys):
    (tmp_path / "minotaur-1.log").write_text("\n".join(event(latency=v) for v in (1, 2, 3, 4)) + "\n")
    (tmp_path / "minotaur-2.log").write_text("\n".join(event(latency=v) for v in (5, 6, 7, 8)) + "\n")
    out = tmp_path / "result.json"
    assert rd.main(["--from-dir", str(tmp_path), "--json-out", str(out)]) == 0
    result = json.loads(out.read_text())
    assert result["overall"]["requests"] == 8
    assert result["overall"]["max_ms"] == 8
    assert result["per_pod"]["minotaur-2"]["p50_ms"] == 6
    assert "NFR-04 balance: PASS" in capsys.readouterr().out


def test_main_without_events_is_exit_2(tmp_path):
    (tmp_path / "minotaur-1.log").write_text("nothing here\n")
    assert rd.main(["--from-dir", str(tmp_path)]) == 2


def test_idle_ready_pod_fails_when_every_pod_is_judged():
    # The steady window judges every Ready pod (min_requests=0): a pod that got
    # no decisions at all is -100 % of the mean, not "not judged".
    verdict = rd.balance({"a": [1.0] * 100, "b": [1.0] * 100, "idle": []}, min_requests=0)
    assert verdict["passed"] is False
    assert verdict["deviation"]["idle"] == -1.0
    assert verdict["skipped"] == []


def test_no_requests_at_all_cannot_be_judged():
    assert rd.balance({"a": [], "b": []}, min_requests=0)["passed"] is None


def ticks(start, end, rate):
    """Request times from start to end (s) at ``rate`` per second."""
    return [start + i / rate for i in range(int((end - start) * rate))]


def test_interval_view_ignores_a_pod_that_joined_inside_a_slice():
    # Two pods from 0 s, a third from 25 s: per slice the balancer is even,
    # although the third pod's total is far below the others'.
    times = {"a": ticks(0, 60, 100), "b": ticks(0, 60, 100), "late": ticks(25, 60, 100)}
    totals = rd.balance({pod: [1.0] * len(t) for pod, t in times.items()}, min_requests=0)
    assert totals["passed"] is False
    slices = rd.interval_balance(times, 10)
    assert slices["passed"] is True
    # The last slice is skipped: no pod served after the run ended.
    assert [s["pods"] for s in slices["slices"]] == [2, 2, 2, 3, 3, 0]


def test_interval_view_fails_an_uneven_slice():
    times = {"a": ticks(0, 30, 100), "b": sorted(ticks(0, 30, 100) + ticks(10, 20, 100))}
    slices = rd.interval_balance(times, 10)
    assert slices["passed"] is False
    assert slices["judged"] == 2
    assert "+10s" in slices["reason"]


def test_interval_view_skips_thin_slices():
    times = {"a": ticks(0, 30, 2), "b": ticks(0, 30, 2)}
    slices = rd.interval_balance(times, 10)
    assert slices["passed"] is None
    assert slices["skipped"] == 3


def test_main_prints_the_interval_view(tmp_path, capsys):
    for pod, offset in (("minotaur-1", 0), ("minotaur-2", 0.005)):
        lines = []
        for i in range(2000):
            t = 1_765_000_000 + offset + i * 0.01
            stamp = rd.datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
            lines.append(
                json.dumps(
                    {
                        "ts": stamp,
                        "event": "http_request",
                        "method": "POST",
                        "path": "/decide",
                        "status": 200,
                        "latency_ms": 1.0,
                    }
                )
            )
        (tmp_path / f"{pod}.log").write_text("\n".join(lines) + "\n")
    assert rd.main(["--from-dir", str(tmp_path), "--intervals", "5"]) == 0
    out = capsys.readouterr().out
    assert "per 5 s slice: PASS" in out


def test_es_mode_counts_slices_and_latency(monkeypatch, capsys):
    t0 = 1_765_000_000_000  # ms

    def lat():
        return {"pct": {"values": {"50.0": 1.0, "95.0": 2.0, "99.0": 3.0}}, "max": {"value": 9.0}}

    def pod(name, n, first, last):
        return {"key": name, "doc_count": n, **lat(), "first": {"value": first}, "last": {"value": last}}

    response = {
        "aggregations": {
            **lat(),
            # "late" joined 30 s into a 60 s run: its total is lower, every slice is even.
            "pods": {"buckets": [pod("a", 600, t0, t0 + 60_000), pod("late", 300, t0 + 30_000, t0 + 60_000)]},
            "slices": {
                "buckets": [
                    {
                        "key": t0 + k * 10_000,
                        "pods": {
                            "buckets": [{"key": "a", "doc_count": 100}]
                            + ([{"key": "late", "doc_count": 100}] if k >= 3 else [])
                        },
                    }
                    for k in range(6)
                ]
            },
        }
    }
    seen = {}

    def fake_search(url, index, body):
        seen["body"] = body
        return response

    monkeypatch.setattr(rd, "es_search", fake_search)
    code = rd.main(
        ["--from-es", "http://es:9200", "--after", "A", "--before", "B", "--min-requests", "0", "--intervals", "10"]
    )
    out = capsys.readouterr().out
    assert code == 1  # totals 600 vs 300: +33.3 % of the mean
    assert "NFR-04 balance: FAIL" in out and "+33.3%" in out
    assert "per 10 s slice: PASS" in out
    assert seen["body"]["query"]["bool"]["filter"][-1] == {"range": {"@timestamp": {"gte": "A", "lt": "B"}}}


def test_es_mode_needs_a_window():
    with pytest.raises(SystemExit):
        rd.main(["--from-es", "http://es:9200"])
