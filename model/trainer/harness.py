"""Simulated bot games for the fun gate, the ablation, the settings sweep and
the app pipeline's fun check (FR-M-11, FR-M-19, FR-M-20, FR-D-23).

Each game is played in one process by the real components, not copies:

* the game server's session engine (``game/app/session.py``) and rules
  (``game/app/rules.py``): game start, the Appendix D request built from
  what the Minotaur may know, the check of every decision and the FR-M-22
  fallback, the speed schedules, perception and the four endings;
* the sim bots' policies (``simbots/simbots/bots.py``), seeing exactly the
  ``welcome`` and ``state`` messages a client receives;
* the Minotaur policy under test, behind the strict Appendix D schema
  (``DecisionRequest`` in, ``DecisionResponse`` out), as the service does.

Only the network is left out, so a game takes milliseconds instead of up to
45 s, and the outcome depends only on the seed: the same seed gives the same
active exit, player start, Minotaur start and bot randomness, whichever
Minotaur plays. That is what makes the ablation (FR-M-19) an identical-
conditions comparison. The bot's keys are applied from the tick after the
``state`` they answer, as over the WebSocket with no late input.

A game's seed for style ``k`` of ``n`` styles, game ``i``, is
``seed + i * n + k``: the plan of ``simbots.run``.
"""

from __future__ import annotations

import json
import math
import random
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from mazecore.buildinfo import BuildInfo
from mazecore.decision_api import DecisionRequest, DecisionResponse
from mazecore.eventlog import EventLog
from mazecore.maze import Level
from mazecore.movement import Direction, PlayerInput
from mazecore.policy import Observation, RuleBasedPolicy
from mazecore.settings import RuleSettings

import trainer.paths  # noqa: F401  (puts game/ and simbots/ on sys.path)
from app.rules import Rules
from app.session import DecisionOutcome, GameSession
from simbots.bots import BOTS

FINISHED = ("escaped", "caught", "timeout")
SIM_CONFIG_HASH = "0" * 16  # the in-process decider is the same process: no rollout to detect


class _EventCounter:
    """A stream for the game's events that counts fallbacks and errors and,
    if given a list, keeps every event (tests rebuild datasets from them)."""

    def __init__(self, keep: list[dict] | None = None) -> None:
        self.fallbacks = 0
        self.errors = 0
        self.keep = keep

    def write(self, line: str) -> None:
        if '"event":"fallback"' in line:
            self.fallbacks += 1
        elif '"event":"error"' in line:
            self.errors += 1
        if self.keep is not None and line.strip():
            self.keep.append(json.loads(line))

    def flush(self) -> None:
        pass


def _cell(value: list[int] | None) -> tuple[int, int] | None:
    return None if value is None else (value[0], value[1])


class InProcessDecider:
    """The minotaur service's decision path without HTTP: strict request
    validation, the policy, a strict response. Records decision times, and
    optionally every request (to replay against the real service later)."""

    def __init__(self, policy: Any, *, record: bool = False) -> None:
        self.policy = policy
        self.record = record
        self.latencies_ms: list[float] = []
        self.requests: list[str] = []

    @property
    def model_version(self) -> str:
        return getattr(self.policy, "model_version", "rule-based")

    def decide(self, body: dict) -> DecisionOutcome:
        started = time.perf_counter()
        req = DecisionRequest.model_validate(body)
        decision = self.policy.decide(
            Observation(
                tick=req.tick,
                minotaur=_cell(req.minotaur),
                idle_ticks=req.idle_ticks,
                sighting=_cell(req.sighting),
                noise=_cell(req.noise),
                memory=req.memory,
            )
        )
        response = DecisionResponse(
            move=None if decision.move is None else decision.move.name.lower(),
            mode=decision.mode,
            predicted_exit=decision.predicted_exit,
            exit_confidence=decision.exit_confidence,
            intercept_cell=None if decision.intercept_cell is None else list(decision.intercept_cell),
            model_version=decision.model_version,
            memory=decision.memory,
        )
        elapsed = (time.perf_counter() - started) * 1000
        self.latencies_ms.append(elapsed)
        if self.record:
            self.requests.append(json.dumps(body, separators=(",", ":")))
        return DecisionOutcome(response, None, elapsed)


@dataclass
class SimGame:
    style: str
    seed: int
    result: str
    ticks: int
    model_version: str
    fallbacks: int = 0
    errors: int = 0
    catch_cell: list[int] | None = None
    settings: dict[str, Any] = field(default_factory=dict)

    @property
    def finished(self) -> bool:
        return self.result in FINISHED


def play_game(
    level: Level,
    rules: RuleSettings,
    decider: InProcessDecider,
    style: str,
    seed: int,
    *,
    settings_label=None,
    events_out: list[dict] | None = None,
) -> SimGame:
    """One game; with ``events_out``, the game server's events are appended to it."""
    counter = _EventCounter(events_out)
    events = EventLog("game", BuildInfo("sim", "sim", decider.model_version), stream=counter)
    session = GameSession(
        game_id=f"sim-{style}-{seed}",
        rules=Rules(level, rules),
        policy=RuleBasedPolicy(level, rules),  # the game server's FR-M-22 fallback
        events=events,
        config_hash=SIM_CONFIG_HASH,
        nickname=style,
        bot_style=style,
        rng=random.Random(seed),
    )
    bot = BOTS[style](session.welcome("sim", decider.model_version), random.Random(seed))
    keys: tuple[str | None, bool] = (None, False)
    while True:
        decision = session.resolve(decider.decide(session.decision_request()))
        direction = None if keys[0] is None else Direction.parse(keys[0])
        tick = session.apply(decision, PlayerInput(direction, keys[1]))
        if tick.ended:
            break
        keys = bot.act(tick.state)
    end = session.end_message()
    return SimGame(
        style=style,
        seed=seed,
        result=end["result"],
        ticks=end["tick"],
        model_version=decider.model_version,
        fallbacks=counter.fallbacks,
        errors=counter.errors,
        catch_cell=end["catch_cell"],
        settings=dict(settings_label or {}),
    )


def plan(styles: Sequence[str], games_per_style: int, seed: int) -> list[tuple[str, int]]:
    return [(style, seed + i * len(styles) + k) for i in range(games_per_style) for k, style in enumerate(styles)]


def run_games(
    level: Level,
    rules: RuleSettings,
    decider: InProcessDecider,
    styles: Sequence[str],
    games_per_style: int,
    seed: int,
    *,
    settings_label: Mapping[str, Any] | None = None,
    resume: Path | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> list[SimGame]:
    """Play the plan. With ``resume``, every finished game is appended to that
    JSON-lines file as it completes and games already in it are not replayed,
    so a long run (the sweep) can stop and continue."""
    done: dict[tuple[str, int], SimGame] = {}
    if resume is not None and resume.is_file():
        for line in resume.read_text().splitlines():
            record = json.loads(line)
            if dict(record.get("settings") or {}) == dict(settings_label or {}):
                done[(record["style"], record["seed"])] = SimGame(**record)
    jobs = plan(styles, games_per_style, seed)
    games: list[SimGame] = []
    for number, (style, game_seed) in enumerate(jobs, start=1):
        game = done.get((style, game_seed))
        if game is None:
            game = play_game(level, rules, decider, style, game_seed, settings_label=settings_label)
            if resume is not None:
                resume.parent.mkdir(parents=True, exist_ok=True)
                with resume.open("a") as fh:
                    fh.write(json.dumps(asdict(game), separators=(",", ":")) + "\n")
        games.append(game)
        if progress is not None:
            progress(number, len(jobs))
    return games


def catch_summary(games: Iterable[SimGame]) -> dict[str, Any]:
    """Catch rate = caught / finished games (escaped, caught, timeout), overall
    and per style, with the counts it is computed from. Abandoned or failed
    games are counted separately and never in the rate."""
    games = list(games)

    def block(subset: list[SimGame]) -> dict[str, Any]:
        results = Counter(g.result for g in subset)
        finished = sum(results.get(r, 0) for r in FINISHED)
        return {
            "games": len(subset),
            "finished": finished,
            "escaped": results.get("escaped", 0),
            "caught": results.get("caught", 0),
            "timeout": results.get("timeout", 0),
            "incomplete": len(subset) - finished,
            "catch_rate": round(results.get("caught", 0) / finished, 4) if finished else None,
            "fallbacks": sum(g.fallbacks for g in subset),
            "errors": sum(g.errors for g in subset),
        }

    styles = sorted({g.style for g in games})
    return {
        **block(games),
        "model_version": sorted({g.model_version for g in games}),
        "styles": {s: block([g for g in games if g.style == s]) for s in styles},
    }


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0..100)."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, min(len(ordered), math.ceil(q / 100 * len(ordered))))
    return round(ordered[rank - 1], 3)
