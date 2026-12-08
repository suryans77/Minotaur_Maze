"""The Minotaur's observation track: what it has seen or heard of the player,
and when (SRS 3.1, Appendix B "Offline scoring", FR-M-23).

The exit predictor's features (``features/``) are computed from this track,
never from the player's true position. It is built by one function,
``observe``, in two places:

* **serving**: the ML Minotaur (``mazecore.intercept``) calls it once per
  decision with the request's ``sighting`` and ``noise``, and keeps the track
  in its ``memory`` between decisions (the API is stateless, Appendix D);
* **training and offline scoring**: ``features.replay`` rebuilds the same
  calls from a game's ``game_start`` and ``step`` events.

Both therefore produce the same track for the same game, observation by
observation, which a test checks.

An observation is made at the end of a tick and used by the decision for
the next one (Appendix D): ``sighting`` and ``noise`` in the request for tick
*t* were observed at the end of tick *t − 1* (tick 0 is game start). When
both are present the sighting wins, as in the rule-based policy. Only the
last ``TRACK_LENGTH`` observations are kept; every consumer uses only those,
so the truncation is part of the contract, not an approximation.

Memory format (inside the ``"ml"`` memory key)::

    [[x, y, tick, kind], ...]     # oldest first, kind 0 = sighting, 1 = noise
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from mazecore.maze import Cell

SIGHTING, NOISE = 0, 1
TRACK_LENGTH = 12


@dataclass(frozen=True)
class Sighting:
    """One observation of the player: their cell at the end of ``tick``."""

    cell: Cell
    tick: int
    kind: int  # SIGHTING or NOISE

    @property
    def heard(self) -> bool:
        return self.kind == NOISE


Track = tuple[Sighting, ...]
EMPTY: Track = ()


def observe(track: Track, decision_tick: int, sighting: Cell | None, noise: Cell | None) -> Track:
    """The track as the decision for ``decision_tick`` knows it: ``track`` plus
    what was observed at the end of the previous tick, if anything."""
    if decision_tick < 1:
        raise ValueError(f"decision ticks start at 1, got {decision_tick}")
    if sighting is not None:
        new = Sighting(sighting, decision_tick - 1, SIGHTING)
    elif noise is not None:
        new = Sighting(noise, decision_tick - 1, NOISE)
    else:
        return track
    if track and track[-1].tick >= new.tick:
        return track  # already recorded (a repeated request): never double-count
    return (*track, new)[-TRACK_LENGTH:]


def dump(track: Track) -> list[list[int]]:
    return [[s.cell[0], s.cell[1], s.tick, s.kind] for s in track]


def _int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse(raw: Any) -> Track | None:
    """The track ``dump`` wrote, or ``None`` if ``raw`` is not one."""
    if not isinstance(raw, list) or len(raw) > TRACK_LENGTH:
        return None
    track: list[Sighting] = []
    for item in raw:
        if not (isinstance(item, list) and len(item) == 4 and all(_int(v) for v in item)):
            return None
        x, y, tick, kind = item
        if tick < 0 or kind not in (SIGHTING, NOISE) or (track and track[-1].tick >= tick):
            return None
        track.append(Sighting((x, y), tick, kind))
    return tuple(track)


def last(track: Sequence[Sighting]) -> Sighting | None:
    return track[-1] if track else None
