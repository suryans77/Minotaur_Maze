"""Dataset generator: bot games in batches, with a manifest, resume and
Elasticsearch verification (Build Plan, Phase 3; SRS FR-M-06).

    python -m simbots.datagen play   --run-id p3-purposeful --styles exit_rusher,backtracker \\
                                     --games-per-style 160 --url ws://192.168.49.2:30800/ws
    python -m simbots.datagen verify --run-id p3-purposeful
    python -m simbots.datagen report --run-id p3-purposeful
    python -m simbots.datagen query  --runs p3-purposeful        # the training query

**A run is a plan.** ``--styles``, ``--games-per-style`` and ``--seed`` fix a
list of jobs: job *i* is one game of one style whose bot plays with seed
``seed + i``. ``--batch-size`` cuts the list into batches, played one batch
at a time with at most ``--concurrency`` games at once. The manifest
``datasets/runs/<run-id>.json`` records the plan and every game played,
written after each game, so nothing completed is lost if the run stops.

**Resume and rerun.** ``play`` on an existing run checks the plan is the same
(it refuses otherwise) and plays only the jobs that have no complete game
yet, up to ``--max-attempts`` tries each. A job is never played twice once it
has a complete game, so rerunning a run, or a batch, adds no duplicate games.
Every attempt, complete or not, stays in the manifest with its ``game_id``, so
an incomplete game that reached Elasticsearch is known and kept out.

**Verification** queries Elasticsearch for every complete game of the run,
waits until its events have arrived, and validates them
(``simbots.dataset.GameValidator``). Each game gets a verdict: ``valid``, or
``invalid`` with the reasons. A game is never counted as stored until
Elasticsearch returns it. A game with late inputs (``simbots.client``) is
invalid: the bot did not play exactly its policy.

**Back-pressure.** Between batches the generator reads Elasticsearch heap use
and indexing pressure (``--es-url``) and waits while either is high, and it
pauses ``--pause`` seconds so Filebeat and Logstash keep up.

Server-side randomness (start cell, active exit, Minotaur start) belongs to
the game server and is not seeded by the runner; the bot seeds are.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from simbots.bots import PURPOSEFUL, STYLES
from simbots.client import GAME_TIMEOUT_SECONDS, GameResult, play
from simbots.dataset import REPO_ROOT, Elasticsearch, GameValidator, fetch_games, load_exclusions, training_query

MANIFEST_DIR = REPO_ROOT / "datasets" / "runs"
SCHEMA = 1
PLAN_KEYS = ("styles", "games_per_style", "seed", "batch_size")
# Elasticsearch back-pressure thresholds (single node, 768 MB heap).
MAX_HEAP_PERCENT = 85.0
MAX_INDEXING_SHARE = 0.5


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class Job:
    index: int
    style: str
    seed: int


def plan(styles: Sequence[str], games_per_style: int, seed: int, batch_size: int) -> list[list[Job]]:
    """The run's jobs in batches. Styles are interleaved, so every batch has a
    mix of them and a partial run is still balanced."""
    if games_per_style < 1 or batch_size < 1:
        raise ValueError("games_per_style and batch_size must be at least 1")
    jobs = [
        Job(i * len(styles) + k, style, seed + i * len(styles) + k)
        for i in range(games_per_style)
        for k, style in enumerate(styles)
    ]
    return [jobs[i : i + batch_size] for i in range(0, len(jobs), batch_size)]


def kind_of(styles: Sequence[str]) -> str:
    kinds = {"purposeful" if s in PURPOSEFUL else "aimless" for s in styles}
    return kinds.pop() if len(kinds) == 1 else "mixed"


class Manifest:
    """``datasets/runs/<run-id>.json``: the plan, every game played, and verdicts."""

    def __init__(self, path: Path, data: dict[str, Any]) -> None:
        self.path = path
        self.data = data

    @classmethod
    def open(cls, run_id: str, directory: Path = MANIFEST_DIR) -> Manifest:
        path = directory / f"{run_id}.json"
        if not path.is_file():
            raise SystemExit(f"no manifest for run {run_id!r} at {path}")
        return cls(path, json.loads(path.read_text()))

    @classmethod
    def create_or_resume(cls, run_id: str, config: dict[str, Any], directory: Path = MANIFEST_DIR) -> Manifest:
        path = directory / f"{run_id}.json"
        if path.is_file():
            manifest = cls(path, json.loads(path.read_text()))
            old = {k: manifest.data["config"].get(k) for k in PLAN_KEYS}
            new = {k: config[k] for k in PLAN_KEYS}
            if old != new:
                raise SystemExit(f"run {run_id!r} exists with a different plan {old}; use a new --run-id")
            manifest.data["config"].update({k: v for k, v in config.items() if k not in PLAN_KEYS})
            return manifest
        manifest = cls(
            path,
            {
                "schema": SCHEMA,
                "run_id": run_id,
                "kind": kind_of(config["styles"]),
                "created": now(),
                "updated": now(),
                "config": config,
                "games": [],
                "verification": None,
            },
        )
        manifest.save()
        return manifest

    def save(self) -> None:
        self.data["updated"] = now()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, indent=1, sort_keys=False) + "\n")
        os.replace(tmp, self.path)  # atomic: a crash never leaves half a manifest

    @property
    def games(self) -> list[dict[str, Any]]:
        return self.data["games"]

    def attempts(self, job: int) -> list[dict[str, Any]]:
        return [g for g in self.games if g["job"] == job]

    def done(self, job: int) -> bool:
        return any(g["complete"] for g in self.attempts(job))

    def record(self, job: Job, batch: int, result: GameResult) -> None:
        self.games.append({"job": job.index, "batch": batch, "finished": now(), **result.as_dict()})
        self.save()

    def complete_games(self) -> list[dict[str, Any]]:
        return [g for g in self.games if g["complete"] and g.get("game_id")]


# --- play -------------------------------------------------------------------------------------


async def play_batch(
    url: str, jobs: Sequence[Job], concurrency: int, timeout: float, on_result, player=play
) -> list[GameResult]:
    gate = asyncio.Semaphore(concurrency)

    async def one(job: Job) -> GameResult:
        async with gate:
            result = await player(url, job.style, job.seed, timeout)
        on_result(job, result)
        return result

    return await asyncio.gather(*(one(job) for job in jobs))


def wait_for_es(es: Elasticsearch | None, log, max_wait: float = 120.0) -> None:
    """Back-pressure: wait while Elasticsearch heap or indexing pressure is high."""
    if es is None:
        return
    deadline = time.monotonic() + max_wait
    while True:
        try:
            p = es.pressure()
        except Exception as exc:  # a monitoring failure must not stop generation
            log(f"  (could not read Elasticsearch pressure: {exc})")
            return
        share = p["indexing_bytes"] / p["indexing_limit_bytes"] if p["indexing_limit_bytes"] else 0.0
        if p["heap_used_percent"] < MAX_HEAP_PERCENT and share < MAX_INDEXING_SHARE:
            log(f"  Elasticsearch heap {p['heap_used_percent']:.0f} %, indexing pressure {100 * share:.1f} %")
            return
        if time.monotonic() > deadline:
            log(f"  Elasticsearch still under pressure ({p}); continuing")
            return
        log(f"  Elasticsearch under pressure (heap {p['heap_used_percent']:.0f} %); waiting")
        time.sleep(5)


def run_play(args, log=print, player=play) -> int:
    styles = [s.strip() for s in args.styles.split(",") if s.strip()]
    unknown = set(styles) - set(STYLES)
    if unknown or not styles:
        raise SystemExit(f"unknown styles {sorted(unknown)}; choose from {list(STYLES)}")
    config = {
        "styles": styles,
        "games_per_style": args.games_per_style,
        "seed": args.seed,
        "batch_size": args.batch_size,
        "url": args.url,
        "concurrency": args.concurrency,
        "timeout": args.timeout,
        "max_attempts": args.max_attempts,
        "time_scale": args.time_scale,
        "target": args.target,
    }
    manifest = Manifest.create_or_resume(args.run_id, config, Path(args.manifest_dir))
    batches = plan(styles, args.games_per_style, args.seed, args.batch_size)
    es = Elasticsearch.from_env(args.es_url) if args.es_url else None
    log(f"run {args.run_id}: {sum(map(len, batches))} games in {len(batches)} batches -> {manifest.path}")

    played_batches = 0
    for number, batch in enumerate(batches):
        todo = [j for j in batch if not manifest.done(j.index) and len(manifest.attempts(j.index)) < args.max_attempts]
        if not todo:
            continue
        if args.max_batches and played_batches >= args.max_batches:
            log(f"stopping after {played_batches} batch(es) (--max-batches)")
            break
        wait_for_es(es, log)
        log(f"batch {number + 1}/{len(batches)}: {len(todo)} game(s)")

        def on_result(job: Job, result: GameResult, number=number) -> None:
            manifest.record(job, number, result)
            status = result.result if result.complete else f"INCOMPLETE ({result.error or result.close_code})"
            late = f" late_inputs={result.late_inputs}" if result.late_inputs else ""
            log(f"  {job.style:<14} {status:<10} ticks={result.ticks:<4} wall={result.wall_seconds}s{late}")

        asyncio.run(play_batch(args.url, todo, args.concurrency, args.timeout, on_result, player))
        played_batches += 1
        if args.pause and number + 1 < len(batches):
            time.sleep(args.pause)

    jobs = [j for b in batches for j in b]
    missing = [j for j in jobs if not manifest.done(j.index)]
    summary = summarise(manifest)
    log(json.dumps(summary["played"], separators=(",", ":")))
    if missing:
        log(f"{len(missing)} of {len(jobs)} job(s) have no complete game yet; run `play` again to resume")
        return 1
    return 0


# --- verify -----------------------------------------------------------------------------------


def arrived(events: Sequence[Mapping[str, Any]], ticks: int) -> bool:
    """Whether every event a game of ticks ticks writes has been indexed:
    events from the game pod and from the minotaur pod travel separately."""
    counts = Counter(e.get("event") for e in events)
    return (
        counts["game_start"] >= 1
        and counts["game_end"] >= 1
        and counts["step"] >= ticks
        and counts["prediction_outcome"] >= 10
        and counts["minotaur_decision"] + counts["fallback"] >= ticks
    )


def run_verify(args, log=print, es: Elasticsearch | None = None, validator: GameValidator | None = None) -> int:
    manifest = Manifest.open(args.run_id, Path(args.manifest_dir))
    es = Elasticsearch.from_env(args.es_url) if es is None else es
    validator = GameValidator() if validator is None else validator
    exclusions = load_exclusions(Path(args.exclusions))
    games = manifest.complete_games()
    ids = [g["game_id"] for g in games]
    styles = {g["game_id"]: g["style"] for g in games}
    log(f"verifying {len(ids)} complete game(s) of run {args.run_id} in Elasticsearch")

    ticks = {g["game_id"]: g["ticks"] for g in games}
    deadline = time.monotonic() + args.wait
    while True:
        events = fetch_games(es, ids)
        pending = [gid for gid in ids if not arrived(events.get(gid, []), ticks[gid])]
        if not pending or time.monotonic() > deadline:
            break
        log(f"  {len(pending)} game(s) not fully in Elasticsearch yet; waiting")
        time.sleep(10)
    verdicts = {gid: validator.validate(gid, events.get(gid, []), styles[gid], exclusions) for gid in ids}

    late = {g["game_id"]: g["late_inputs"] for g in games if g.get("late_inputs")}
    for gid, count in late.items():
        verdicts[gid].problems.append(f"{count} late input(s): the bot did not play exactly its policy")
        verdicts[gid].valid = False
    for g in manifest.games:
        verdict = verdicts.get(g.get("game_id"))
        if verdict is not None and g["complete"]:
            g["verdict"] = "valid" if verdict.valid else "invalid"
            g["problems"] = verdict.problems
            g["indexed_events"] = verdict.events
        elif g.get("game_id"):
            g["verdict"] = "incomplete"
    manifest.data["verification"] = {"verified": now(), "es_url": es.url, **summarise(manifest)["verified"]}
    manifest.save()
    for gid, v in verdicts.items():
        if not v.valid:
            log(f"  INVALID {styles[gid]:<14} {gid}: {'; '.join(v.problems)}")
    log(json.dumps(manifest.data["verification"], separators=(",", ":")))
    return 0 if all(v.valid for v in verdicts.values()) else 1


# --- report and query -------------------------------------------------------------------------


def summarise(manifest: Manifest) -> dict[str, Any]:
    games = manifest.games
    played: dict[str, Any] = {"attempted": len(games), "complete": 0, "styles": {}}
    verified: dict[str, Any] = {"valid": 0, "invalid": 0, "incomplete": 0, "events": Counter(), "styles": {}}
    for style in manifest.data["config"]["styles"]:
        mine = [g for g in games if g["style"] == style]
        complete = [g for g in mine if g["complete"]]
        results = Counter(g["result"] for g in complete)
        finished = [g for g in complete if g["result"] in ("escaped", "caught", "timeout")]
        speedups = [g["duration_s"] / g["wall_seconds"] for g in complete if g["wall_seconds"]]
        played["styles"][style] = {
            "attempted": len(mine),
            "complete": len(complete),
            **{r: results.get(r, 0) for r in ("escaped", "caught", "timeout", "abandoned")},
            "catch_rate": round(results.get("caught", 0) / len(finished), 3) if finished else None,
            "late_inputs": sum(g.get("late_inputs", 0) for g in mine),
            "median_speedup": round(statistics.median(speedups), 2) if speedups else None,
        }
        played["complete"] += len(complete)
        valid = [g for g in mine if g.get("verdict") == "valid"]
        verified["styles"][style] = {
            "valid": len(valid),
            "invalid": sum(g.get("verdict") == "invalid" for g in mine),
            "incomplete": sum(not g["complete"] for g in mine),
        }
        for key in ("valid", "invalid", "incomplete"):
            verified[key] += verified["styles"][style][key]
        for g in valid:
            verified["events"].update(g.get("indexed_events", {}))
    verified["events"] = dict(sorted(verified["events"].items()))
    verified["events_total"] = sum(verified["events"].values())
    verified["valid_game_ids"] = sorted(g["game_id"] for g in games if g.get("verdict") == "valid")
    verified["excluded"] = [
        {"game_id": g.get("game_id"), "style": g["style"], "verdict": g.get("verdict"), "problems": g.get("problems")}
        for g in games
        if g.get("verdict") in ("invalid", "incomplete") or not g["complete"]
    ]
    return {"played": played, "verified": verified}


def run_report(args, log=print) -> int:
    manifest = Manifest.open(args.run_id, Path(args.manifest_dir))
    summary = summarise(manifest)
    header = (
        f"{'style':<14} {'played':>6} {'done':>5} {'esc':>4} {'caught':>6} {'t/o':>4} {'late':>5} {'x':>5} {'valid':>6}"
    )
    log(f"run {args.run_id} ({manifest.data['kind']}), created {manifest.data['created']}")
    log(header)
    for style, p in summary["played"]["styles"].items():
        v = summary["verified"]["styles"][style]
        log(
            f"{style:<14} {p['attempted']:>6} {p['complete']:>5} {p['escaped']:>4} {p['caught']:>6} "
            f"{p['timeout']:>4} {p['late_inputs']:>5} {p['median_speedup'] or '-':>5} {v['valid']:>6}"
        )
    log(f"events indexed for valid games: {summary['verified']['events']}")
    return 0


def run_query(args, log=print) -> int:
    valid: list[str] = []
    for run_id in args.runs.split(","):
        valid += Manifest.open(run_id.strip(), Path(args.manifest_dir)).data["verification"]["valid_game_ids"]
    styles = PURPOSEFUL if args.styles == "purposeful" else [s.strip() for s in args.styles.split(",")]
    log(json.dumps({"query": training_query(valid, load_exclusions(Path(args.exclusions)), styles)}))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest-dir", default=str(MANIFEST_DIR))
    parser.add_argument("--exclusions", default=str(REPO_ROOT / "datasets" / "exclusions.json"))
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("play", help="play a run's games (resumes an existing run)")
    p.add_argument("--run-id", required=True)
    p.add_argument("--url", required=True, help="game WebSocket URL, e.g. the game-datagen Service")
    p.add_argument("--styles", default=",".join(sorted(PURPOSEFUL)))
    p.add_argument("--games-per-style", type=int, required=True)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--batch-size", type=int, default=40)
    p.add_argument("--concurrency", type=int, default=3)
    p.add_argument("--timeout", type=float, default=GAME_TIMEOUT_SECONDS, help="wall seconds per game")
    p.add_argument("--max-attempts", type=int, default=2, help="tries per job before giving up")
    p.add_argument("--max-batches", type=int, default=0, help="stop after this many batches (0: all)")
    p.add_argument("--pause", type=float, default=5.0, help="seconds between batches")
    p.add_argument("--es-url", default="", help="Elasticsearch URL for back-pressure checks (optional)")
    p.add_argument("--time-scale", type=float, default=None, help="GAME_TIME_SCALE of the target (recorded)")
    p.add_argument("--target", default="", help="free text recorded in the manifest, e.g. the image")

    v = sub.add_parser("verify", help="validate a run's games in Elasticsearch")
    v.add_argument("--run-id", required=True)
    v.add_argument("--es-url", default=None)
    v.add_argument("--wait", type=float, default=180.0, help="seconds to wait for late events")

    r = sub.add_parser("report", help="print a run's summary")
    r.add_argument("--run-id", required=True)

    q = sub.add_parser("query", help="print the training query for verified runs")
    q.add_argument("--runs", required=True, help="comma-separated run ids")
    q.add_argument("--styles", default="purposeful", help="'purposeful' or comma-separated styles")

    args = parser.parse_args(argv)
    commands = {"play": run_play, "verify": run_verify, "report": run_report, "query": run_query}
    return commands[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
