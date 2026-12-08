"""Check the FR-M-16 accuracy alert's query on controlled data, in the live
Elasticsearch, without touching real data:

    python3 elk/kibana/check_accuracy_alert.py

Creates two scratch indices outside every minotaur-* pattern (so no data view,
dashboard, rule or lifecycle policy sees them), with the real event mappings
(elk/elasticsearch/component-minotaur-events-mappings.json), loads made-up
prediction_outcome and model_trained documents for five model versions, runs
the rule's ES|QL (elk/kibana/alerts/rule-minotaur-model-accuracy.json) with
only its FROM clause pointed at the scratch indices, checks which models it
flags, and deletes the indices again, also on failure. Re-running it gives
the same result.

  model-901  gate 45 %, live 30 % over 400 outcomes (+100 fallback misses)  -> alert (15 points)
  model-902  gate 45 %, live 40 % over 400 outcomes                         -> no alert (5 points)
  model-903  gate 45 %, live 20 % over 100 outcomes                         -> no alert (too few)
  model-904  no gate score (no model_trained), live 10 % over 400           -> no alert
  model-905  gate 45 %, live exactly 35 % over 400 outcomes                 -> no alert (not *more* than 10)

Logs in as `elastic` with ELASTIC_PASSWORD from the environment or .env; the
password is never printed. Standard library only.
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RULE = REPO / "elk" / "kibana" / "alerts" / "rule-minotaur-model-accuracy.json"
MAPPINGS = REPO / "elk" / "elasticsearch" / "component-minotaur-events-mappings.json"
SCRATCH = ("p4check-accuracy-ai", "p4check-accuracy-pipeline")


def password() -> str:
    value = os.environ.get("ELASTIC_PASSWORD", "")
    env = REPO / ".env"
    if not value and env.is_file():
        for line in env.read_text().splitlines():
            if line.startswith("ELASTIC_PASSWORD="):
                value = line.split("=", 1)[1].strip()
    if not value:
        sys.exit("ELASTIC_PASSWORD is not set (environment or .env)")
    return value


class ES:
    def __init__(self, url: str, secret: str) -> None:
        self.url = url.rstrip("/")
        self.auth = "Basic " + base64.b64encode(f"elastic:{secret}".encode()).decode()

    def __call__(self, method: str, path: str, body=None, ndjson: bool = False, ok=(200, 201)):
        data = None
        headers = {"Authorization": self.auth}
        if body is not None:
            data = body.encode() if ndjson else json.dumps(body).encode()
            headers["Content-Type"] = "application/x-ndjson" if ndjson else "application/json"
        request = urllib.request.Request(self.url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            if exc.code in ok:
                return json.loads(exc.read() or b"{}")
            raise RuntimeError(f"{method} {path}: {exc.code} {exc.read()[:300]!r}") from None


def outcomes(version: str, correct: int, total: int, fallback_misses: int = 0) -> list[dict]:
    docs = []
    for i in range(total):
        docs.append({"event": "prediction_outcome", "model_version": version, "from_fallback": False,
                     "correct": i < correct, "game_time_pct": 10 * (i % 10 + 1),
                     "@timestamp": "2026-12-06T00:00:00Z"})
    for _ in range(fallback_misses):  # must never count towards the model
        docs.append({"event": "prediction_outcome", "model_version": version, "from_fallback": True,
                     "correct": False, "game_time_pct": 50, "@timestamp": "2026-12-06T00:00:00Z"})
    return docs


def trained(version: str, mean: float) -> dict:
    return {"event": "model_trained", "service": "trainer", "model_version": version,
            "metrics": {"accuracy_mean": mean, "accuracy_at_gate": mean}, "@timestamp": "2026-12-05T00:00:00Z"}


def main() -> int:
    es = ES(os.environ.get("ES_URL", "http://localhost:9200"), password())
    rule = json.loads(RULE.read_text())
    esql = rule["params"]["esqlQuery"]["esql"]
    scratch_esql = re.sub(r"^FROM \S+", f"FROM {SCRATCH[0]},{SCRATCH[1]}", esql)
    assert scratch_esql != esql
    mappings = json.loads(MAPPINGS.read_text())["template"]["mappings"]
    ai = (outcomes("model-901", 120, 400, fallback_misses=100) + outcomes("model-902", 160, 400)
          + outcomes("model-903", 20, 100) + outcomes("model-904", 40, 400) + outcomes("model-905", 140, 400))
    pipeline = [trained("model-901", 0.45), trained("model-902", 0.45), trained("model-903", 0.45),
                trained("model-905", 0.45)]
    try:
        for index in SCRATCH:
            es("DELETE", f"/{index}", ok=(200, 404))
            es("PUT", f"/{index}", {"settings": {"number_of_shards": 1, "number_of_replicas": 0},
                                    "mappings": mappings})
        for index, docs in zip(SCRATCH, (ai, pipeline), strict=True):
            lines = "".join(json.dumps({"index": {}}) + "\n" + json.dumps(d) + "\n" for d in docs)
            result = es("POST", f"/{index}/_bulk?refresh=true", lines, ndjson=True)
            assert not result.get("errors"), "bulk indexing failed"
        answer = es("POST", "/_query?format=json", {"query": scratch_esql})
        names = [c["name"] for c in answer["columns"]]
        rows = [dict(zip(names, row, strict=True)) for row in answer["values"]]
        print("flagged:", json.dumps(rows))
        assert [r["model_version"] for r in rows] == ["model-901"], rows
        row = rows[0]
        assert (row["live_pct"], row["gate_pct"], row["drop_points"], row["outcomes"]) == (30.0, 45.0, 15.0, 400), row
        print("PASS: only model-901 alerts (live 30.0 % vs gate 45.0 %, 15.0 points, 400 outcomes); "
              "fallback outcomes, small drops, a drop of exactly 10 points, too few outcomes and a model "
              "without a gate score do not")
        return 0
    finally:
        for index in SCRATCH:
            es("DELETE", f"/{index}", ok=(200, 404))


if __name__ == "__main__":
    sys.exit(main())
