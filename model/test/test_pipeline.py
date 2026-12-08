"""The model pipeline's commands end to end on a small corpus (Jenkinsfile.model).

Covers what the pipeline relies on: gates that fail exit 1 with the measured
value and the reason in the log; the verdict refuses a candidate with a
failed or missing gate, and a controlled gate-test candidate always; the
latency gate against an HTTP service; the FR-D-23 fun check; the events.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import FakeElasticsearch

from trainer.__main__ import EXIT_FAILED, EXIT_UNUSABLE, main
from trainer.data import fetch_dataset, save_dataset
from trainer.train import read_metadata


@pytest.fixture
def dataset_file(corpus, config, window_end, tmp_path):
    path = tmp_path / "dataset.json.gz"
    save_dataset(fetch_dataset(FakeElasticsearch(corpus), config, end=window_end, log=lambda _: None), path)
    return path


@pytest.fixture
def trained(dataset_file, config, write_config, tmp_path):
    cfg = write_config(config)
    out = tmp_path / "model"
    assert (
        main(
            [
                "--config",
                str(cfg),
                "train",
                "--dataset",
                str(dataset_file),
                "--out",
                str(out),
                "--build",
                "52",
                "--commit",
                "abc123",
            ]
        )
        == 0
    )
    return cfg, out


class FakeMinotaur(BaseHTTPRequestHandler):
    version = "model-52"
    status = 200

    def do_GET(self):  # noqa: N802
        self._send(200, {"status": "ok", "model_version": self.version, "config_hash": "feedfacefeedface"})

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["config_hash"] == "feedfacefeedface"  # the load test speaks the service's config
        self._send(self.status, {"model_version": self.version, "move": None})

    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def service():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeMinotaur)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_a_failing_gate_stops_the_pipeline_with_the_number(trained, dataset_file, tmp_path, capsys):
    cfg, model = trained
    code = main(
        [
            "--config",
            str(cfg),
            "gates",
            "--dataset",
            str(dataset_file),
            "--model",
            str(model),
            "--requests-out",
            str(tmp_path / "req.jsonl"),
        ]
    )
    out = capsys.readouterr().out
    meta = read_metadata(model)
    fun = meta["gates"]["fun"]
    if fun["passed"]:
        pytest.skip("this corpus happened to land in the band")
    assert code == EXIT_FAILED
    assert f"catch_rate={fun['measured']['catch_rate']}" in out and "reason: catch rate" in out
    assert meta["metrics"]["accuracy_at_gate"] == meta["gates"]["quality"]["measured"]["candidate"]
    assert (
        meta["metrics"]["checkpoint_accuracy"]["candidate"]["50"]["n"] > 0
        or meta["metrics"]["checkpoint_accuracy"]["candidate"][50]["n"] > 0
    )
    assert main(["verdict", "--model", str(model)]) == EXIT_FAILED


def test_all_gates_passing_is_the_only_way_through(
    trained, dataset_file, config, write_config, tmp_path, service, capsys
):
    cfg_path, model = trained
    config["gates"]["fun"].update(min_catch_rate=0.0, max_catch_rate=1.0)  # a band any rate is in
    cfg = write_config(config)
    requests = tmp_path / "req.jsonl"
    assert main(
        [
            "--config",
            str(cfg),
            "gates",
            "--dataset",
            str(dataset_file),
            "--model",
            str(model),
            "--requests-out",
            str(requests),
        ]
    ) in (0, EXIT_FAILED)
    if not read_metadata(model)["gates"]["quality"]["passed"]:
        pytest.skip("the tiny model did not beat the baseline on this corpus")
    assert main(["verdict", "--model", str(model)]) == EXIT_FAILED  # latency gate missing
    assert "latency   MISSING" in capsys.readouterr().out
    assert (
        main(
            [
                "--config",
                str(cfg),
                "latency",
                "--model",
                str(model),
                "--url",
                service,
                "--requests",
                str(requests),
                "--requests-count",
                "200",
            ]
        )
        == 0
    )
    latency = read_metadata(model)["gates"]["latency"]
    assert latency["passed"] and latency["measured"]["requests"] == 200 and latency["measured"]["failures"] == 0
    assert main(["verdict", "--model", str(model)]) == 0


def test_latency_gate_fails_on_errors_and_wrong_versions(trained, dataset_file, tmp_path, service, monkeypatch):
    cfg, model = trained
    requests = tmp_path / "req.jsonl"
    requests.write_text(json.dumps({"tick": 1, "config_hash": "0" * 16}) + "\n")
    monkeypatch.setattr(FakeMinotaur, "status", 500)
    assert (
        main(
            [
                "--config",
                str(cfg),
                "latency",
                "--model",
                str(model),
                "--url",
                service,
                "--requests",
                str(requests),
                "--requests-count",
                "20",
            ]
        )
        == EXIT_FAILED
    )
    gate = read_metadata(model)["gates"]["latency"]
    assert gate["measured"]["failures"] == 20 and any("500" in r for r in gate["reasons"])
    monkeypatch.setattr(FakeMinotaur, "status", 200)
    monkeypatch.setattr(FakeMinotaur, "version", "model-1")
    assert (
        main(["--config", str(cfg), "latency", "--model", str(model), "--url", service, "--requests", str(requests)])
        == EXIT_UNUSABLE
    )  # the service is not serving the candidate


def test_a_gate_test_candidate_is_never_published(dataset_file, config, write_config, tmp_path, capsys):
    cfg = write_config(config)
    out = tmp_path / "m"
    assert (
        main(
            [
                "--config",
                str(cfg),
                "train",
                "--dataset",
                str(dataset_file),
                "--out",
                str(out),
                "--build",
                "9",
                "--commit",
                "x",
                "--gate-test",
                "untrained",
            ]
        )
        == 0
    )
    meta = read_metadata(out)
    meta["gates"] = {n: {"passed": True, "measured": {}, "reasons": []} for n in ("quality", "fun", "latency")}
    (out / "metadata.json").write_text(json.dumps(meta))
    assert main(["verdict", "--model", str(out)]) == EXIT_FAILED
    assert "GATE TEST" in capsys.readouterr().out


def test_missing_data_or_model_is_not_a_gate_failure(tmp_path, capsys):
    assert main(["gates", "--dataset", str(tmp_path / "none.json.gz"), "--model", str(tmp_path)]) == EXIT_UNUSABLE
    assert "no model" in capsys.readouterr().err


def test_fun_check_fails_outside_the_band(config, write_config, tmp_path, capsys):
    """FR-D-23: the app pipeline's check, here against the rule-based Minotaur."""
    config["fun_check"].update(min_catch_rate=0.95, max_catch_rate=1.0)
    report = tmp_path / "fun.json"
    assert main(["--config", str(write_config(config)), "fun-check", "--out", str(report)]) == EXIT_FAILED
    result = json.loads(report.read_text())
    assert result["model_version"] == "rule-based" and not result["passed"]
    assert result["measured"]["finished"] == 10 and "outside" in result["reasons"][0]
    config["fun_check"].update(min_catch_rate=0.0, max_catch_rate=1.0)
    assert main(["--config", str(write_config(config)), "fun-check"]) == 0


def test_sweep_and_ablation_reports(trained, config, write_config, tmp_path):
    cfg, model = trained
    cfg = write_config(config)
    assert main(["--config", str(cfg), "sweep", "--model", str(model), "--out", str(tmp_path / "s.json")]) == 0
    sweep = json.loads((tmp_path / "s.json").read_text())
    assert len(sweep["combinations"]) == 3 and not sweep["full_sweep"]
    best = min(sweep["combinations"], key=lambda r: r["objective"])
    assert sweep["selected"]["speed"] == best["speed"]
    assert main(["--config", str(cfg), "ablation", "--model", str(model), "--out", str(tmp_path / "a.json")]) == 0
    ablation = json.loads((tmp_path / "a.json").read_text())
    assert ablation["rule_based"]["finished"] == ablation["ml"]["finished"] == 10
    assert ablation["ml"]["model_version"] == ["model-52"] and ablation["rule_based"]["model_version"] == ["rule-based"]


def test_events_carry_the_appendix_b_fields(trained, capsys):
    _, model = trained
    meta = read_metadata(model)
    meta["gates"] = {
        "fun": {"passed": False, "reasons": ["too easy"], "measured": {"catch_rate": 0.1, "by_style": {"a": 0.1}}}
    }
    meta["metrics"] = {"accuracy_at_gate": 0.4}
    (model / "metadata.json").write_text(json.dumps(meta))
    assert main(["event", "model_trained", "--model", str(model), "--dry-run"]) == 0
    event = json.loads(capsys.readouterr().out)
    assert event["event"] == "model_trained" and event["service"] == "trainer"
    assert {"metrics", "rows", "data_window", "gates", "model_version", "build"} <= set(event)
    assert event["gates"]["fun"] == {"passed": False, "reasons": ["too easy"], "catch_rate": 0.1}
    assert (
        main(
            [
                "event",
                "model_deployed",
                "--build",
                "52",
                "--model-version",
                "model-52",
                "--image",
                "suryans77/minotaur:model-52",
                "--commit",
                "abc",
                "--dry-run",
            ]
        )
        == 0
    )
    deployed = json.loads(capsys.readouterr().out)
    assert deployed["event"] == "model_deployed" and deployed["image"].endswith(":model-52")
