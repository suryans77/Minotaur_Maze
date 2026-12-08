"""Training data from Elasticsearch (FR-M-06, FR-M-07, Build Plan Phase 3).

``fetch_dataset`` reads, for the configured window (default 7 days):

1. every bot ``game_end`` of a purposeful or aimless style in the window;
2. minus every game in ``datasets/exclusions.json``;
3. if ``require_manifest``, only games a dataset run verified
   (``datasets/runs/<run>.json``, ``verification.valid_game_ids``);
4. then all of those games' events, each game validated again from its
   indexed events with the Phase 3 validator (``simbots.dataset``), against
   the current level and settings: a game played under other rules, or
   incomplete, is dropped and counted, never trained on.

Purposeful games (``exit_rusher``, ``backtracker``) are split into train and
test **by game** (``is_test``); aimless games are never trained on and form
the adversarial evaluation set (FR-M-06).

The result is a compact, self-describing JSON file: for each game only what
the offline replay needs (``game_start`` and the per-tick ``step`` fields the
Minotaur's observations are rebuilt from, Appendix B "Offline scoring"),
plus the label (the active exit) and the result. Training, the gates and
their reports read that file, so a pipeline run trains and scores on exactly
the data it fetched, and the file can be archived with the build.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from trainer.paths import REPO_ROOT

DATASET_SCHEMA = 1
FIELDS = (
    "ts",
    "event",
    "game_id",
    "source",
    "bot_style",
    "player_nick",
    "active_exit",
    "start_cell",
    "minotaur_seen",
    "minotaur_start",
    "tick",
    "x",
    "y",
    "minotaur_heard",
    "minotaur_x",
    "minotaur_y",
    "result",
    "duration_s",
    "exit_used",
    "catch_x",
    "catch_y",
    "game_time_pct",
    "actual_exit",
    "build",
)


class DataError(RuntimeError):
    """The data cannot train a model: too little of it, or none in the window."""


def utc(ts: datetime) -> str:
    return ts.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def is_test(game_id: str, salt: str, fraction: float) -> bool:
    """Train/test split by game (FR-M-07): deterministic in the game id alone."""
    digest = hashlib.sha256(f"{salt}{game_id}".encode()).hexdigest()
    return int(digest[:8], 16) / 0x100000000 < fraction


def manifest_ids(runs: Sequence[str], directory: Path = REPO_ROOT / "datasets" / "runs") -> set[str]:
    """Game ids every listed dataset run verified as valid; all runs if none listed."""
    paths = [directory / f"{run}.json" for run in runs] if runs else sorted(directory.glob("*.json"))
    ids: set[str] = set()
    for path in paths:
        if not path.is_file():
            raise DataError(f"dataset manifest {path} does not exist")
        verification = json.loads(path.read_text()).get("verification") or {}
        ids.update(verification.get("valid_game_ids") or [])
    return ids


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime

    @classmethod
    def ending(cls, end: datetime, days: float) -> Window:
        return cls(end - timedelta(days=days), end)

    def as_dict(self, days: float) -> dict[str, Any]:
        return {"from": utc(self.start), "to": utc(self.end), "days": days}


def window_query(window: Window, styles: Iterable[str]) -> dict:
    return {
        "bool": {
            "filter": [
                {"term": {"event.keyword": "game_end"}},
                {"term": {"source.keyword": "bot"}},
                {"terms": {"bot_style.keyword": sorted(styles)}},
                {"range": {"@timestamp": {"gte": utc(window.start), "lt": utc(window.end)}}},
            ]
        }
    }


def compact_game(game_id: str, style: str, events: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Only what the replay and the labels need, from a validated game."""
    start = next(e for e in events if e.get("event") == "game_start")
    end = next(e for e in events if e.get("event") == "game_end")
    steps = sorted((e for e in events if e.get("event") == "step"), key=lambda e: e["tick"])
    return {
        "game_id": game_id,
        "bot_style": style,
        "active_exit": start["active_exit"],
        "start_cell": start["start_cell"],
        "minotaur_seen": bool(start.get("minotaur_seen")),
        "minotaur_start": start["minotaur_start"],
        "result": end.get("result"),
        "build": start.get("build"),
        # [tick, x, y, minotaur_seen, minotaur_heard, minotaur_x, minotaur_y]:
        # the per-tick fields the Minotaur's knowledge is rebuilt from (Appendix
        # B, "Offline scoring"). x, y are used only on ticks it observed them.
        "steps": [
            [
                s["tick"],
                s["x"],
                s["y"],
                int(bool(s.get("minotaur_seen"))),
                int(bool(s.get("minotaur_heard"))),
                s["minotaur_x"],
                s["minotaur_y"],
            ]
            for s in steps
        ],
    }


def fetch_events(es, indices: str, game_ids: Sequence[str], chunk: int = 50) -> dict[str, list[dict]]:
    """Every indexed event of these games, grouped by game id, in batches."""
    events: dict[str, list[dict]] = defaultdict(list)
    for i in range(0, len(game_ids), chunk):
        query = {"terms": {"game_id.keyword": list(game_ids[i : i + chunk])}}
        for doc in es.search_all(indices, query, FIELDS):
            events[doc["game_id"]].append(doc)
    return events


def fetch_dataset(es, config: Mapping[str, Any], *, end: datetime | None = None, log=print) -> dict[str, Any]:
    from simbots.dataset import GameValidator, load_exclusions

    data = config["data"]
    end = datetime.now(UTC) if end is None else end
    window = Window.ending(end, data["window_days"])
    purposeful, aimless = list(data["purposeful_styles"]), list(data["aimless_styles"])
    exclusions = load_exclusions(REPO_ROOT / data["exclusions"])

    ends = list(es.search_all(data["indices"], window_query(window, purposeful + aimless), ("game_id", "bot_style")))
    style_of: dict[str, str] = {}
    for doc in ends:
        style_of.setdefault(doc["game_id"], doc["bot_style"])
    counts: dict[str, Any] = {"in_window": len(style_of)}
    excluded = sorted(gid for gid in style_of if gid in exclusions)
    for gid in excluded:
        del style_of[gid]
    counts["excluded"] = len(excluded)
    if data["require_manifest"]:
        allowed = manifest_ids(data["runs"])
        outside = [gid for gid in style_of if gid not in allowed]
        for gid in outside:
            del style_of[gid]
        counts["not_in_a_verified_run"] = len(outside)
    log(f"window {utc(window.start)} .. {utc(window.end)}: {counts}; fetching {len(style_of)} games")

    ids = sorted(style_of)
    events = fetch_events(es, data["indices"], ids)
    validator = GameValidator()
    games, invalid = [], []
    for gid in ids:
        verdict = validator.validate(gid, events.get(gid, []), style_of[gid], exclusions)
        if verdict.valid:
            games.append(compact_game(gid, style_of[gid], events[gid]))
        else:
            invalid.append({"game_id": gid, "bot_style": style_of[gid], "problems": verdict.problems[:3]})
    counts["invalid"] = len(invalid)
    counts["valid_by_style"] = dict(sorted(Counter(g["bot_style"] for g in games).items()))
    purposeful_games = [g for g in games if g["bot_style"] in purposeful]
    if len(purposeful_games) < data["min_games"]:
        raise DataError(
            f"only {len(purposeful_games)} valid purposeful games in the {data['window_days']}-day window "
            f"(need {data['min_games']}); widen data.window_days or generate data (Jenkinsfile.datagen)"
        )
    for game in games:
        if game["bot_style"] in purposeful:
            game["split"] = "test" if is_test(game["game_id"], data["split_salt"], data["test_fraction"]) else "train"
        else:
            game["split"] = "aimless"
    return {
        "schema": DATASET_SCHEMA,
        "fetched_at": utc(datetime.now(UTC)),
        "window": window.as_dict(data["window_days"]),
        "selection": {
            "purposeful_styles": purposeful,
            "aimless_styles": aimless,
            "require_manifest": data["require_manifest"],
            "runs": list(data["runs"]),
            "split_salt": data["split_salt"],
            "test_fraction": data["test_fraction"],
            "counts": counts,
        },
        "games": games,
        "invalid": invalid,
    }


def save_dataset(dataset: Mapping[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(dataset, fh, separators=(",", ":"))


def load_dataset(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        dataset = json.load(fh)
    if dataset.get("schema") != DATASET_SCHEMA:
        raise DataError(f"{path}: dataset schema {dataset.get('schema')!r}, expected {DATASET_SCHEMA}")
    return dataset


def split(dataset: Mapping[str, Any], name: str) -> list[dict[str, Any]]:
    return [g for g in dataset["games"] if g["split"] == name]


def summary(dataset: Mapping[str, Any]) -> dict[str, Any]:
    games = dataset["games"]
    by_split = Counter(g["split"] for g in games)
    rows = Counter()
    for g in games:
        rows[g["split"]] += len(g["steps"])
    return {
        "games": {k: by_split.get(k, 0) for k in ("train", "test", "aimless")},
        "rows": {k: rows.get(k, 0) for k in ("train", "test", "aimless")},
        "by_style": dict(sorted(Counter(g["bot_style"] for g in games).items())),
        "train_test_overlap": len(
            {g["game_id"] for g in split(dataset, "train")} & {g["game_id"] for g in split(dataset, "test")}
        ),
    }
