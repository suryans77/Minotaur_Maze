"""``model_trained`` and ``model_deployed`` events (SRS Appendix B, 8.1).

Neither is written by a pod, so the model pipeline POSTs each one, as one
JSON object, to the Logstash HTTP input on ``127.0.0.1`` (the same input,
and the same convention, as ``app_deployed`` and ``pipeline_run``). Logstash
routes both to ``minotaur-pipeline-*``; Kibana draws ``model_deployed`` as a
deploy marker.

``model_trained`` carries the Appendix B fields ``metrics``, ``rows``,
``data_window`` and ``gates`` (pass or fail per gate with measured values),
plus ``model_version``. Nothing secret is in either event.
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any


def _ts() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def model_trained(metadata: Mapping[str, Any]) -> dict[str, Any]:
    metrics = metadata.get("metrics", {})
    return {
        "ts": _ts(),
        "event": "model_trained",
        "service": "trainer",
        "build": metadata["build"],
        "model_version": metadata["model_version"],
        "commit": metadata["git_commit"],
        "rows": metadata["data"]["train_rows"],
        "games": metadata["data"]["games"],
        "data_window": metadata["data_window"],
        "metrics": {
            "accuracy_at_gate": metrics.get("accuracy_at_gate"),
            "accuracy_mean": metrics.get("accuracy_mean"),
            "baseline_at_gate": metrics.get("baseline_at_gate"),
            "production_at_gate": metrics.get("production_at_gate"),
            "catch_rate": metrics.get("catch_rate"),
            "latency_p95_ms": metrics.get("latency_p95_ms"),
        },
        "gates": {
            name: {"passed": gate["passed"], "reasons": gate["reasons"], **_flat(gate["measured"])}
            for name, gate in metadata.get("gates", {}).items()
        },
    }


def _flat(measured: Mapping[str, Any]) -> dict[str, Any]:
    """Scalars only: nested tables stay in the metadata, out of the index mapping."""
    return {k: v for k, v in measured.items() if not isinstance(v, dict | list)}


def model_deployed(*, build: str, model_version: str, image: str, commit: str) -> dict[str, Any]:
    return {
        "ts": _ts(),
        "event": "model_deployed",
        "service": "pipeline",
        "build": build,
        "model_version": model_version,
        "image": image,
        "commit": commit,
    }


def post(url: str, event: Mapping[str, Any], timeout: float = 5.0) -> None:
    request = urllib.request.Request(
        url, data=json.dumps(event).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (localhost input)
        if response.status >= 300:
            raise RuntimeError(f"Logstash answered {response.status}")
