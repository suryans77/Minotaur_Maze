"""The bot dataset in Elasticsearch: fetch a game's events, validate them, and
build the training query (Build Plan, Phase 3; SRS FR-M-06, FR-M-07, Appendix B).

A game is accepted into the dataset only when Elasticsearch holds a coherent,
complete record of it. ``validate_game`` checks, from the indexed events alone:

* exactly one ``game_start`` and one terminal ``game_end`` (escaped, caught or
  timeout; ``abandoned`` is not a played game);
* every event carries the game's id, ``source: bot`` and the bot style the
  runner played (and ``player_nick``, which bots set to their style);
* one ``step`` per tick, ticks 1..T with no gap or repeat, and
  ``duration_s == T / tick_rate``; a timeout lasted exactly ``max_ticks``;
* the player's path is legal: it starts next to ``start_cell``, stays on
  walkable cells, moves at most ``run_speed`` cells in a straight line per
  tick, and actually moves at least once;
* the ending agrees with the path: an escape ends on the active exit through
  ``exit_used == active_exit``; a catch has a catch cell next to the final cell;
* exactly ten ``prediction_outcome`` events (10 % ... 100 %) for the active exit;
* one decision per tick: ``minotaur_decision`` plus ``fallback`` events cover T,
  and neither exceeds T;
* no event was indexed twice (the Phase 2 data has a few duplicated documents,
  from before ingestion was made idempotent).

Known bad games (``datasets/exclusions.json``) are never accepted, whatever
their events look like. The training query selects games by an allow-list of
validated ids, so a game that was never validated cannot leak in, and by
``bot_style``, so aimless bots are excluded from training by construction.

Credentials: user ``elastic`` (or ``ES_USER``) with ``ELASTIC_PASSWORD`` from
the environment, or from the repository's ``.env``. Passwords are never
printed or written to a manifest.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mazecore.maze import Level, load_level
from mazecore.settings import RuleSettings, load_rule_settings

from simbots.bots import PURPOSEFUL, STYLES

REPO_ROOT = Path(__file__).resolve().parents[2]
EXCLUSIONS_PATH = REPO_ROOT / "datasets" / "exclusions.json"
GAME_INDICES = "minotaur-game-*,minotaur-ai-*"
TERMINAL = frozenset({"escaped", "caught", "timeout"})
CHECKPOINTS = tuple(range(10, 101, 10))
# Only what validation reads; the trainer fetches its own fields.
FIELDS = (
    "ts",  # with the other fields, tells a repeated document from two events
    "event",
    "game_id",
    "source",
    "bot_style",
    "player_nick",
    "active_exit",
    "start_cell",
    "tick",
    "x",
    "y",
    "result",
    "duration_s",
    "exit_used",
    "catch_x",
    "catch_y",
    "game_time_pct",
    "actual_exit",
    "build",
)


# --- Elasticsearch ------------------------------------------------------------------------


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
    return values


class Elasticsearch:
    """The few Elasticsearch calls the dataset needs, over plain HTTP (no client library)."""

    def __init__(self, url: str, user: str, password: str, timeout: float = 30.0) -> None:
        self.url = url.rstrip("/")
        self.timeout = timeout
        self._auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()

    @classmethod
    def from_env(cls, url: str | None = None, env_file: Path = REPO_ROOT / ".env") -> Elasticsearch:
        env = {**read_env_file(env_file), **os.environ}
        password = env.get("ELASTIC_PASSWORD", "")
        if not password:
            raise SystemExit("ELASTIC_PASSWORD is not set (environment or .env)")
        return cls(url or env.get("ES_URL", "http://localhost:9200"), env.get("ES_USER", "elastic"), password)

    def request(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method)
        req.add_header("Authorization", self._auth)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                return json.loads(response.read() or b"null")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:500]
            raise RuntimeError(f"Elasticsearch {method} {path}: HTTP {exc.code}: {detail}") from None

    def search_all(self, index: str, query: Mapping[str, Any], fields: Sequence[str]) -> Iterable[dict]:
        """Every matching document, through a point in time (stable paging)."""
        pit = self.request("POST", f"/{index}/_pit?keep_alive=2m")["id"]
        after = None
        try:
            while True:
                body: dict[str, Any] = {
                    "size": 5000,
                    "query": query,
                    "_source": list(fields),
                    "pit": {"id": pit, "keep_alive": "2m"},
                    "sort": [{"@timestamp": "asc"}, {"_shard_doc": "asc"}],
                    "track_total_hits": False,
                }
                if after is not None:
                    body["search_after"] = after
                hits = self.request("POST", "/_search", body)["hits"]["hits"]
                if not hits:
                    return
                for hit in hits:
                    yield {"_id": hit["_id"], "_index": hit["_index"], **hit["_source"]}
                after = hits[-1]["sort"]
        finally:
            try:
                self.request("DELETE", "/_pit", {"id": pit})
            except RuntimeError:
                pass

    def pressure(self) -> dict[str, float]:
        """JVM heap use and indexing pressure on the (single) node: the
        generator's back-pressure signal between batches."""
        stats = self.request("GET", "/_nodes/stats/jvm,indexing_pressure")
        node = next(iter(stats["nodes"].values()))
        memory = node.get("indexing_pressure", {}).get("memory", {})
        return {
            "heap_used_percent": float(node["jvm"]["mem"]["heap_used_percent"]),
            "indexing_bytes": float(memory.get("current", {}).get("all_in_bytes", 0)),
            "indexing_limit_bytes": float(memory.get("limit_in_bytes", 0)),
        }


def fetch_games(es: Elasticsearch, game_ids: Sequence[str], chunk: int = 50) -> dict[str, list[dict]]:
    """Every indexed event of these games, grouped by game id."""
    events: dict[str, list[dict]] = defaultdict(list)
    for i in range(0, len(game_ids), chunk):
        query = {"terms": {"game_id.keyword": list(game_ids[i : i + chunk])}}
        for doc in es.search_all(GAME_INDICES, query, FIELDS):
            events[doc["game_id"]].append(doc)
    return events


# --- Exclusions -----------------------------------------------------------------------------


def load_exclusions(path: Path = EXCLUSIONS_PATH) -> dict[str, str]:
    """``{game_id: reason}`` from the committed exclusion list."""
    data = json.loads(path.read_text())
    return {entry["game_id"]: entry["reason"] for entry in data["games"]}


# --- Validation -----------------------------------------------------------------------------


@dataclass
class Verdict:
    game_id: str
    valid: bool
    problems: list[str] = field(default_factory=list)
    events: dict[str, int] = field(default_factory=dict)
    result: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"valid": self.valid, "problems": self.problems, "events": self.events, "result": self.result}


class GameValidator:
    """Checks one game's indexed events against the rules of the level it was played on."""

    def __init__(self, level: Level | None = None, rules: RuleSettings | None = None) -> None:
        self.level = load_level() if level is None else level
        self.rules = load_rule_settings() if rules is None else rules
        maze = self.level.maze
        self.walkable = maze.walkable
        self.exits = {e.id: e.cell for e in maze.exits}

    def validate(
        self, game_id: str, events: Sequence[Mapping[str, Any]], style: str, exclusions: Mapping[str, str] = {}
    ) -> Verdict:
        problems: list[str] = []
        counts = Counter(e.get("event") for e in events)
        verdict = Verdict(game_id, False, problems, dict(sorted(counts.items())))
        if game_id in exclusions:
            problems.append(f"excluded: {exclusions[game_id]}")
        if not events:
            problems.append("no events indexed")
            return verdict

        # The same document twice: identical content under two _ids.
        seen = Counter(
            json.dumps({k: v for k, v in e.items() if k not in ("_id", "_index")}, sort_keys=True) for e in events
        )
        duplicated = sum(n - 1 for n in seen.values() if n > 1)
        if duplicated:
            problems.append(f"{duplicated} event(s) indexed twice")

        for e in events:
            if e.get("game_id") != game_id:
                problems.append(f"{e.get('event')} belongs to game {e.get('game_id')}")
                break
        for e in events:
            if e.get("source") != "bot" or e.get("bot_style") != style:
                problems.append(f"{e.get('event')} tagged source={e.get('source')} bot_style={e.get('bot_style')}")
                break

        starts = [e for e in events if e.get("event") == "game_start"]
        ends = [e for e in events if e.get("event") == "game_end"]
        if len(starts) != 1 or len(ends) != 1:
            problems.append(f"{len(starts)} game_start and {len(ends)} game_end")
            return verdict
        start, end = starts[0], ends[0]
        verdict.result = end.get("result")
        if start.get("player_nick") != style:
            problems.append(f"player_nick {start.get('player_nick')!r} is not the bot style")
        if end.get("result") not in TERMINAL:
            problems.append(f"result {end.get('result')!r} is not a played game")

        steps = sorted((e for e in events if e.get("event") == "step"), key=lambda e: e.get("tick") or 0)
        ticks = [e.get("tick") for e in steps]
        total = len(steps)
        if ticks != list(range(1, total + 1)):
            problems.append(f"step ticks are not 1..{total} without gaps or repeats")
        if total < 1:
            problems.append("no step events")
            return verdict
        if round(total / self.rules.tick_rate, 3) != end.get("duration_s"):
            problems.append(f"duration_s {end.get('duration_s')} does not match {total} steps")
        if end.get("result") == "timeout" and total != self.rules.max_ticks:
            problems.append(f"timeout after {total} ticks, not {self.rules.max_ticks}")

        problems.extend(self._path_problems(start, steps))
        problems.extend(self._ending_problems(start, end, steps[-1]))

        outcomes = [e for e in events if e.get("event") == "prediction_outcome"]
        if sorted(e.get("game_time_pct") for e in outcomes) != list(CHECKPOINTS):
            problems.append(f"{len(outcomes)} prediction_outcome events, not one per 10 % checkpoint")
        if any(e.get("actual_exit") != start.get("active_exit") for e in outcomes):
            problems.append("prediction_outcome.actual_exit is not the active exit")

        decisions, fallbacks = counts.get("minotaur_decision", 0), counts.get("fallback", 0)
        if decisions > total or fallbacks > total or decisions + fallbacks < total:
            problems.append(f"{decisions} minotaur_decision + {fallbacks} fallback events for {total} ticks")

        verdict.valid = not problems
        return verdict

    def _path_problems(self, start: Mapping[str, Any], steps: Sequence[Mapping[str, Any]]) -> list[str]:
        cell = tuple(start.get("start_cell") or ())
        if cell not in self.walkable:
            return [f"start_cell {list(cell)} is not walkable"]
        moved = False
        for e in steps:
            nxt = (e.get("x"), e.get("y"))
            if nxt not in self.walkable:
                return [f"tick {e.get('tick')}: cell {list(nxt)} is not walkable"]
            dx, dy = nxt[0] - cell[0], nxt[1] - cell[1]
            if dx and dy or abs(dx) + abs(dy) > self.rules.run_speed:
                return [f"tick {e.get('tick')}: illegal move {list(cell)} -> {list(nxt)}"]
            if abs(dx) + abs(dy) == 2 and (cell[0] + dx // 2, cell[1] + dy // 2) not in self.walkable:
                return [f"tick {e.get('tick')}: ran through a wall {list(cell)} -> {list(nxt)}"]
            moved = moved or nxt != cell
            cell = nxt
        return [] if moved else ["the player never moved"]

    def _ending_problems(self, start: Mapping[str, Any], end: Mapping[str, Any], last: Mapping[str, Any]) -> list[str]:
        result, active = end.get("result"), start.get("active_exit")
        final = (last.get("x"), last.get("y"))
        catch = (end.get("catch_x"), end.get("catch_y"))
        problems = []
        if active not in self.exits:
            return [f"active_exit {active!r} is not an exit"]
        if result == "escaped":
            if end.get("exit_used") != active:
                problems.append(f"escaped through {end.get('exit_used')!r}, active exit is {active}")
            if final != self.exits[active]:
                problems.append(f"escaped but the last step is {list(final)}, not the exit")
        elif end.get("exit_used") is not None:
            problems.append(f"exit_used set on a {result} game")
        if result == "caught":
            if None in catch or catch not in self.walkable:
                problems.append(f"caught with catch cell {list(catch)}")
            elif abs(catch[0] - final[0]) + abs(catch[1] - final[1]) > self.rules.run_speed:
                problems.append(f"catch cell {list(catch)} is not next to the last cell {list(final)}")
        elif catch != (None, None):
            problems.append(f"catch cell set on a {result} game")
        return problems


# --- The training query ---------------------------------------------------------------------


def training_query(valid_ids: Iterable[str], exclusions: Mapping[str, str], styles: Iterable[str] = PURPOSEFUL) -> dict:
    """The Elasticsearch query for training data: validated games of the given
    (by default purposeful) bot styles, minus every excluded game."""
    styles = sorted(set(styles))
    unknown = set(styles) - set(STYLES)
    if unknown:
        raise ValueError(f"unknown bot styles {sorted(unknown)}")
    ids = sorted(set(valid_ids) - set(exclusions))
    return {
        "bool": {
            "filter": [
                {"term": {"source.keyword": "bot"}},
                {"terms": {"bot_style.keyword": styles}},
                {"terms": {"game_id.keyword": ids}},
            ],
            "must_not": [{"terms": {"game_id.keyword": sorted(exclusions)}}],
        }
    }
