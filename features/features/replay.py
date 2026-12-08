"""Rebuild what the Minotaur knew at every tick of a logged game (SRS Appendix
B, "Offline scoring"; FR-M-07, FR-M-10, FR-M-18).

The training rows and the offline gates come from here. It replays the
game's ``game_start`` and ``step`` events through ``mazecore.track.observe``,
the same function the live ML Minotaur calls with each request, so what the
decision for tick *t* knew is rebuilt exactly:

* ``game_start.minotaur_seen``: a sighting of ``start_cell`` at game start
  (tick 0), known to the decision for tick 1;
* ``step`` *t*: ``minotaur_seen`` is a sighting, otherwise ``minotaur_heard``
  a noise, of that step's ``x``, ``y`` at the end of tick *t*, known to the
  decision for tick *t + 1*;
* the Minotaur's own cell when deciding tick *t*: ``game_start.minotaur_start``
  for tick 1, then ``step`` *t − 1*'s ``minotaur_x``, ``minotaur_y`` (where
  the game's request for tick *t* places it).

The player's position on other ticks and ``dist_to_exits`` are never read
here: they are not what the Minotaur knew. The active exit is returned
separately, as the label.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from mazecore.maze import Cell
from mazecore.track import EMPTY, Track, observe

CHECKPOINTS = tuple(range(10, 101, 10))  # Appendix B prediction_outcome game_time_pct


class ReplayError(ValueError):
    """The events do not describe one complete, replayable game."""


@dataclass(frozen=True)
class Knowledge:
    """What the decisions of one game knew, tick by tick."""

    tracks: tuple[Track, ...]  # tracks[t - 1]: the track the decision for tick t knew
    minotaur: tuple[Cell, ...]  # minotaur[t - 1]: the Minotaur's cell when deciding tick t


@dataclass(frozen=True)
class ReplayedGame:
    game_id: str
    bot_style: str | None
    source: str | None
    active_exit: int
    result: str | None
    knowledge: Knowledge

    @property
    def ticks(self) -> int:
        """T: the number of ticks applied."""
        return len(self.knowledge.tracks)

    def track_for(self, tick: int) -> Track:
        return self.knowledge.tracks[tick - 1]

    def minotaur_for(self, tick: int) -> Cell:
        return self.knowledge.minotaur[tick - 1]

    def question(self, tick: int) -> tuple[Track, int, Cell]:
        """Everything a predictor may use for the decision of ``tick``."""
        return self.track_for(tick), tick, self.minotaur_for(tick)


def checkpoint_tick(pct: int, ticks: int) -> int:
    """Appendix B: checkpoint ``pct`` of a game of ``ticks`` ticks is tick ceil(pct * T / 100)."""
    if ticks < 1:
        raise ValueError("a game with no ticks has no checkpoints")
    return math.ceil(pct * ticks / 100)


def _cell(value: Any, what: str) -> Cell:
    if not (
        isinstance(value, list | tuple)
        and len(value) == 2
        and all(isinstance(v, int) and not isinstance(v, bool) for v in value)
    ):
        raise ReplayError(f"{what} is not a cell: {value!r}")
    return (value[0], value[1])


def replay_knowledge(game_start: Mapping[str, Any], steps: Sequence[Mapping[str, Any]]) -> Knowledge:
    """What the decision of every tick knew, from the game's events. ``steps``
    must be the game's ``step`` events for ticks 1..T, in order."""
    for expected, step in enumerate(steps, start=1):
        if step.get("tick") != expected:
            raise ReplayError(f"step ticks must be 1..{len(steps)} in order; found {step.get('tick')}")
    start_cell = _cell(game_start.get("start_cell"), "start_cell")
    sighting = start_cell if game_start.get("minotaur_seen") is True else None
    noise = None
    minotaur = _cell(game_start.get("minotaur_start"), "minotaur_start")
    track: Track = EMPTY
    tracks: list[Track] = []
    cells: list[Cell] = []
    for tick, step in enumerate(steps, start=1):
        track = observe(track, tick, sighting, noise)
        tracks.append(track)
        cells.append(minotaur)
        cell = _cell([step.get("x"), step.get("y")], f"step {tick} player cell")
        sighting = cell if step.get("minotaur_seen") is True else None
        noise = cell if step.get("minotaur_heard") is True else None
        minotaur = _cell([step.get("minotaur_x"), step.get("minotaur_y")], f"step {tick} minotaur cell")
    return Knowledge(tuple(tracks), tuple(cells))


def replay_game(events: Sequence[Mapping[str, Any]]) -> ReplayedGame:
    """One game from its indexed events (any order; other event types ignored)."""
    starts = [e for e in events if e.get("event") == "game_start"]
    ends = [e for e in events if e.get("event") == "game_end"]
    if len(starts) != 1:
        raise ReplayError(f"{len(starts)} game_start events")
    start = starts[0]
    steps = sorted((e for e in events if e.get("event") == "step"), key=lambda e: e.get("tick") or 0)
    if not steps:
        raise ReplayError("no step events")
    active = start.get("active_exit")
    if not isinstance(active, int) or isinstance(active, bool):
        raise ReplayError(f"active_exit {active!r} is not an exit id")
    return ReplayedGame(
        game_id=str(start.get("game_id")),
        bot_style=start.get("bot_style"),
        source=start.get("source"),
        active_exit=active,
        result=ends[0].get("result") if len(ends) == 1 else None,
        knowledge=replay_knowledge(start, steps),
    )
