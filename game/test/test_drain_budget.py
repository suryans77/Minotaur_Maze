"""FR-G-18 / FR-D-18: a whole game fits inside the game pods' drain.

``game.max_duration_seconds`` must stay at least 10 s shorter than the game
Deployment's ``terminationGracePeriodSeconds``, so a game that starts just
before a rollout still finishes on the old pod (CR-16). The preStop drain
timeout must fit inside the grace period too.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from mazecore.maze import REPO_ROOT
from mazecore.settings import load_rule_settings

MANIFEST = REPO_ROOT / "k8s" / "game.yaml"
MARGIN_SECONDS = 10


def game_pod_spec(path: Path) -> dict:
    for doc in yaml.safe_load_all(path.read_text(encoding="utf-8")):
        if doc and doc.get("kind") == "Deployment" and doc["metadata"]["name"] == "game":
            return doc["spec"]["template"]["spec"]
    raise AssertionError("no game Deployment in k8s/game.yaml")


@pytest.fixture(scope="module")
def pod() -> dict:
    return game_pod_spec(MANIFEST)


def test_a_whole_game_fits_inside_the_grace_period(pod):
    grace = pod["terminationGracePeriodSeconds"]
    assert load_rule_settings().max_duration_seconds + MARGIN_SECONDS <= grace


def test_the_drain_hook_and_its_timeout_fit_inside_the_grace_period(pod):
    (container,) = pod["containers"]
    assert container["lifecycle"]["preStop"]["exec"]["command"] == ["python", "-m", "app.drain"]
    env = {e["name"]: e["value"] for e in container["env"]}
    assert float(env["DRAIN_TIMEOUT_SECONDS"]) < pod["terminationGracePeriodSeconds"]
    assert container["readinessProbe"]["httpGet"]["path"] == "/ready"
