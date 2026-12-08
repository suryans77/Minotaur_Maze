"""Shared fixtures: a small corpus of real game events, played in-process.

The corpus is played by the real game session, rules and sim bots
(``trainer.harness``) against the rule-based Minotaur, and its events are
indexed in a fake Elasticsearch that answers the two queries the trainer
sends. So the data tests run the trainer on events with exactly the schema
the game server writes, without a cluster.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

import pytest
import yaml
from mazecore.maze import load_level
from mazecore.policy import RuleBasedPolicy
from mazecore.settings import load_rule_settings

from trainer.config import load_config
from trainer.harness import InProcessDecider, plan, play_game

PURPOSEFUL = ["exit_rusher", "backtracker"]
AIMLESS = ["right_turner", "random_walker"]


class FakeElasticsearch:
    """Answers ``search_all`` for the window query and the per-game query."""

    def __init__(self, docs: list[dict]) -> None:
        self.docs = docs

    def search_all(self, index, query, fields):
        if "bool" in query:
            filters = query["bool"]["filter"]
            styles = set(next(f["terms"]["bot_style.keyword"] for f in filters if "terms" in f))
            window = next(f["range"]["@timestamp"] for f in filters if "range" in f)
            matches = (
                d
                for d in self.docs
                if d["event"] == "game_end"
                and d.get("source") == "bot"
                and d.get("bot_style") in styles
                and window["gte"] <= d["@timestamp"] < window["lt"]
            )
        else:
            ids = set(query["terms"]["game_id.keyword"])
            matches = (d for d in self.docs if d.get("game_id") in ids)
        for doc in matches:
            yield {k: doc[k] for k in fields if k in doc}


def play_corpus(level, rules, per_style: dict[str, int], seed: int) -> list[dict]:
    """Events of in-process games, with the minotaur_decision events the
    service would have logged, as documents with an ``@timestamp``."""
    docs: list[dict] = []
    decider = InProcessDecider(RuleBasedPolicy(level, rules))
    for k, (style, n) in enumerate(per_style.items()):
        for _, game_seed in plan([style], n, seed + 1000 * k):
            events: list[dict] = []
            play_game(level, rules, decider, style, game_seed, events_out=events)
            steps = [e for e in events if e["event"] == "step"]
            first = events[0]
            events += [
                {
                    "ts": s["ts"],
                    "event": "minotaur_decision",
                    "service": "minotaur",
                    "game_id": first["game_id"],
                    "source": "bot",
                    "bot_style": style,
                    "tick": s["tick"],
                }
                for s in steps
            ]
            for e in events:
                docs.append({**e, "@timestamp": e["ts"]})
    return docs


@pytest.fixture(scope="session")
def level():
    return load_level()


@pytest.fixture(scope="session")
def rules():
    return load_rule_settings()


@pytest.fixture(scope="session")
def corpus(level, rules) -> list[dict]:
    return play_corpus(level, rules, {**dict.fromkeys(PURPOSEFUL, 40), **dict.fromkeys(AIMLESS, 6)}, seed=10_000)


@pytest.fixture
def config(tmp_path) -> dict:
    """The repository config, made to read the fake corpus: no manifests, an
    empty exclusion list, a lower data floor and fewer simulated games."""
    cfg = copy.deepcopy(load_config())
    exclusions = tmp_path / "exclusions.json"
    exclusions.write_text('{"games": []}')
    cfg["data"].update(require_manifest=False, min_games=20, exclusions=str(exclusions))
    cfg["training"]["num_boost_round"] = 60
    cfg["gates"]["fun"].update(games_per_style=26)
    cfg["ablation"].update(games_per_style=5)
    cfg["sweep"].update(games_per_combination=10)
    cfg["fun_check"].update(games_per_style=5)
    return cfg


@pytest.fixture
def write_config(tmp_path):
    def write(cfg: dict):
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(cfg))
        return path

    return write


@pytest.fixture
def window_end() -> datetime:
    return datetime.now(UTC) + timedelta(hours=1)
