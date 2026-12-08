"""The rule-based Minotaur (SRS 4.2, FR-M-01, FR-M-03, FR-M-22).

The minotaur service and the game server's fallback both call
``RuleBasedPolicy.decide``, so a fallback decision is exactly the decision
the service would have made under the same configuration.

A decision sees only what the Minotaur knows (SRS Appendix D): the tick, its
own cell, how long it has stood still, what it saw or heard at the end of the
previous tick, and its own ``memory`` from the previous decision. It never
sees the active exit or the player's position while unseen.

Modes:

=========  ========================================  ==================================
Mode       When                                      Behaviour
=========  ========================================  ==================================
chase      the player is in sight now                A* towards the player's cell
hunt       not in sight, but a sighting or noise     A* to the last known cell, then
           is recent (``memory_seconds``)            search nearby until memory expires
patrol     nothing recent                            cycle the patrol points just
                                                     outside each exit's safe zone
=========  ========================================  ==================================

A target the Minotaur may not enter (a cell in a safe zone) is replaced by
the nearest cell it may enter. It never chooses a move into a wall or a safe
zone, and once ``idle_ticks`` reaches the anti-camping limit it always moves.
The decision is deterministic: the same observation and memory always give
the same decision.

``predicted_exit`` is the nearest-exit baseline (FR-M-18): the exit with the
shortest walkable path from the player's last known cell, however old, with
ties going to the lowest exit id, or ``None`` if the Minotaur has never seen
or heard the player. The rule-based Minotaur reports it but does not hunt
with it.

Memory format (opaque to the game server; version ``v`` 1)::

    {"v": 1, "known": [x, y] | null, "known_tick": int | null,
     "patrol": int, "last": [x, y] | null, "came_from": [x, y] | null}

``known``/``known_tick``: the player's last known cell and the tick at whose
end it was observed. ``patrol``: index of the current patrol point. ``last``:
the Minotaur's cell at the previous decision. ``came_from``: the cell it
entered its current cell from, so a search does not double back. A memory
that is missing, of another version or malformed starts afresh, as on tick 1.

Phase 4: the memory may also carry one optional key, ``"ml"``, owned by the
ML Minotaur (``mazecore.intercept``): its observation track. This policy
never reads it and passes it through unchanged, so when the game server
falls back to this policy (FR-M-22) the ML Minotaur's state survives the
fallback decision. A memory without ``"ml"`` is exactly the Phase 2 format.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from mazecore import graph as g
from mazecore.maze import Cell, Level
from mazecore.movement import Direction
from mazecore.settings import RuleSettings

MODEL_VERSION = "rule-based"
MEMORY_VERSION = 1
EXTENSION_KEY = "ml"  # owned by mazecore.intercept; passed through untouched
_BASE_KEYS = frozenset({"v", "known", "known_tick", "patrol", "last", "came_from"})
CHASE, HUNT, PATROL = "chase", "hunt", "patrol"


@dataclass(frozen=True)
class Observation:
    """What the Minotaur knows when it decides the move for ``tick``."""

    tick: int
    minotaur: Cell
    idle_ticks: int
    sighting: Cell | None
    noise: Cell | None
    memory: Mapping[str, Any] | None


@dataclass(frozen=True)
class Decision:
    move: Direction | None
    mode: str
    predicted_exit: int | None
    memory: dict[str, Any]
    model_version: str = MODEL_VERSION
    # Model output (Appendix D): None for the rule-based Minotaur.
    exit_confidence: float | None = None
    intercept_cell: Cell | None = None


def _cell(value: Any) -> Cell | None:
    if (
        isinstance(value, list | tuple)
        and len(value) == 2
        and all(isinstance(v, int) and not isinstance(v, bool) for v in value)
    ):
        return (value[0], value[1])
    raise ValueError(f"not a cell: {value!r}")


def _optional_cell(value: Any) -> Cell | None:
    return None if value is None else _cell(value)


@dataclass
class _Memory:
    known: Cell | None = None
    known_tick: int | None = None
    patrol: int = 0
    last: Cell | None = None
    came_from: Cell | None = None
    extension: dict[str, Any] | None = None  # the "ml" key, never read here

    @classmethod
    def parse(cls, raw: Mapping[str, Any] | None, patrol_points: int) -> _Memory:
        """The memory as the policy wrote it, or a fresh one if it is unrecognised."""
        if not isinstance(raw, Mapping) or raw.get("v") != MEMORY_VERSION:
            return cls()
        try:
            keys = set(raw)
            if keys != _BASE_KEYS and keys != _BASE_KEYS | {EXTENSION_KEY}:
                raise ValueError("unexpected keys")
            extension = raw.get(EXTENSION_KEY)
            if extension is not None and not isinstance(extension, Mapping):
                raise ValueError("extension")
            known_tick = raw["known_tick"]
            patrol = raw["patrol"]
            if known_tick is not None and (not isinstance(known_tick, int) or isinstance(known_tick, bool)):
                raise ValueError("known_tick")
            if not isinstance(patrol, int) or isinstance(patrol, bool) or not 0 <= patrol < patrol_points:
                raise ValueError("patrol")
            memory = cls(
                known=_optional_cell(raw["known"]),
                known_tick=known_tick,
                patrol=patrol,
                last=_optional_cell(raw["last"]),
                came_from=_optional_cell(raw["came_from"]),
                extension=None if extension is None else dict(extension),
            )
        except (ValueError, KeyError):
            return cls()
        if (memory.known is None) != (memory.known_tick is None):
            return cls()
        return memory

    def dump(self) -> dict[str, Any]:
        def cell(c: Cell | None) -> list[int] | None:
            return None if c is None else [c[0], c[1]]

        dumped: dict[str, Any] = {
            "v": MEMORY_VERSION,
            "known": cell(self.known),
            "known_tick": self.known_tick,
            "patrol": self.patrol,
            "last": cell(self.last),
            "came_from": cell(self.came_from),
        }
        if self.extension is not None:
            dumped[EXTENSION_KEY] = self.extension
        return dumped


def direction_between(a: Cell, b: Cell) -> Direction:
    """The direction of the single step from ``a`` to the adjacent cell ``b``."""
    for direction in Direction:
        if direction.step(a) == b:
            return direction
    raise ValueError(f"{list(a)} and {list(b)} are not adjacent")


class RuleBasedPolicy:
    """The rule-based Minotaur for one level under one set of rule settings."""

    def __init__(self, level: Level, rules: RuleSettings) -> None:
        self.level = level
        self.rules = rules
        self.maze = level.maze

    # --- derived once per level --------------------------------------------------

    @cached_property
    def region(self) -> dict[Cell, list[Cell]]:
        """Cells the Minotaur may stand on, each with the neighbours it may enter."""
        return self.level.minotaur_graph()

    @cached_property
    def patrol_points(self) -> tuple[Cell, ...]:
        """Per exit, in exit-id order: the cell the Minotaur may enter that is
        nearest to the exit by walkable path, ties to the first in (y, x) order."""
        points = []
        for exit_ in sorted(self.maze.exits, key=lambda e: e.id):
            distance = self.maze.exit_distances[exit_.id]
            points.append(
                min(
                    (c for c in self.region if self.region[c] and c in distance),
                    key=lambda c: (distance[c], c[1], c[0]),
                )
            )
        return tuple(points)

    def nearest_enterable(self, cell: Cell) -> Cell:
        """``cell`` itself if the Minotaur may stand on it, otherwise the nearest
        such cell by walkable path, ties to the first in (y, x) order."""
        if cell in self.region:
            return cell
        distance = g.bfs_distances(self.maze.graph, cell)
        return min((c for c in self.region if c in distance), key=lambda c: (distance[c], c[1], c[0]))

    def nearest_exit(self, cell: Cell) -> int | None:
        """The nearest-exit baseline (FR-M-18) from ``cell``, ties to the lowest id."""
        reachable = [
            (self.maze.exit_distances[e.id][cell], e.id)
            for e in self.maze.exits
            if cell in self.maze.exit_distances[e.id]
        ]
        return min(reachable)[1] if reachable else None

    # --- one decision ----------------------------------------------------------------

    def decide(self, obs: Observation) -> Decision:
        here = obs.minotaur
        if here not in self.region:
            raise ValueError(f"the Minotaur cannot stand at {list(here)}")
        memory = _Memory.parse(obs.memory, len(self.patrol_points))

        # Remember where we came from, so a search never doubles straight back.
        if memory.last is not None and memory.last != here:
            memory.came_from = memory.last
        memory.last = here

        # Observations were made at the end of the previous tick.
        observed = obs.sighting if obs.sighting is not None else obs.noise
        if observed is not None:
            memory.known, memory.known_tick = observed, obs.tick - 1
        recent = (
            memory.known_tick is not None and (obs.tick - 1) - memory.known_tick < self.rules.memory_ticks
        )

        if obs.sighting is not None:
            mode, nxt = CHASE, self._towards(here, self.nearest_enterable(obs.sighting))
        elif recent:
            assert memory.known is not None
            target = self.nearest_enterable(memory.known)
            mode = HUNT
            nxt = self._towards(here, target) if here != target else self._search(here, target, memory)
            if nxt is None and here != target:
                nxt = self._search(here, target, memory)
        else:
            mode, nxt = PATROL, self._patrol(here, memory)

        if nxt is None and obs.idle_ticks >= self.rules.max_idle_ticks:
            nxt = self._any_move(here, memory)  # anti-camping (FR-G-09)

        predicted = None if memory.known is None else self.nearest_exit(memory.known)
        move = None if nxt is None else direction_between(here, nxt)
        return Decision(move=move, mode=mode, predicted_exit=predicted, memory=memory.dump())

    # --- movement rules --------------------------------------------------------------

    def towards(self, here: Cell, target: Cell) -> Cell | None:
        """The next cell on an A* route to ``target`` over the cells the Minotaur
        may enter, or ``None`` if already there or it is unreachable."""
        return self._towards(here, target)

    def any_move(self, here: Cell, came_from: Cell | None) -> Cell | None:
        """A legal move when standing still is no longer allowed (FR-G-09)."""
        return self._any_move(here, _Memory(came_from=came_from))

    def _towards(self, here: Cell, target: Cell) -> Cell | None:
        """The next cell on an A* route to ``target``, or ``None`` if already there
        or it is unreachable."""
        if here == target:
            return None
        route = g.astar(self.region, here, target, g.manhattan)
        return route[1] if route and len(route) > 1 else None

    def _search(self, here: Cell, centre: Cell, memory: _Memory) -> Cell | None:
        """Keep searching around ``centre``: step to the neighbour nearest to it,
        never straight back to where we came from unless it is the only way."""
        options = [c for c in self.region[here] if c != memory.came_from] or list(self.region[here])
        if not options:
            return None
        distance = g.bfs_distances(self.region, centre)
        return min(options, key=lambda c: (distance.get(c, len(self.region)), c[1], c[0]))

    def _patrol(self, here: Cell, memory: _Memory) -> Cell | None:
        points = self.patrol_points
        for _ in range(len(points)):
            if here == points[memory.patrol]:
                memory.patrol = (memory.patrol + 1) % len(points)
                continue
            nxt = self._towards(here, points[memory.patrol])
            if nxt is not None:
                return nxt
            memory.patrol = (memory.patrol + 1) % len(points)  # unreachable: try the next point
        return None

    def _any_move(self, here: Cell, memory: _Memory) -> Cell | None:
        """A legal move when standing still is no longer allowed."""
        options = [c for c in self.region[here] if c != memory.came_from] or list(self.region[here])
        return options[0] if options else None


def last_resort_move(level: Level, here: Cell) -> Direction | None:
    """SRS Appendix D "Last resort": the first cell the Minotaur may legally
    enter, trying up, right, down and left in that order, or ``None``."""
    safe = level.all_safe_cells
    for direction in Direction:
        target = direction.step(here)
        if level.maze.is_walkable(target) and target not in safe:
            return direction
    return None
