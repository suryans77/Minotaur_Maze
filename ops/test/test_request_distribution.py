"""Tests for ops/request_distribution.py (run: python3 -m pytest ops/test)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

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
