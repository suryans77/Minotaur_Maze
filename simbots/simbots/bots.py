"""The four sim bots (SRS FR-M-06).

Each bot sees exactly what a human player sees, nothing more: the ``welcome``
message (whole maze, exits, the active exit, safe zones, its start cell) and
each ``state`` message (its cell, and the Minotaur only while it is in line
of sight). From those it chooses the keys to hold for the next tick.

==============  ===========  ===============================================
Style           Kind         Behaviour
==============  ===========  ===============================================
exit_rusher     purposeful   shortest route to the active exit; runs on
                             straight stretches
backtracker     purposeful   heads for the active exit, but turns back when
                             it sees the Minotaur close by, then re-routes
                             around where it was seen
right_turner    aimless      follows the right-hand wall; ignores the exits
random_walker   aimless      wanders: keeps going along corridors, picks a
                             random way at each junction
==============  ===========  ===============================================

Purposeful bots are the cold-start training data; aimless ones are kept for
the gate and load-test sets (FR-M-06).
"""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from mazecore import graph as g
from mazecore.maze import walkable_graph

Cell = tuple[int, int]
DIRECTIONS: dict[str, Cell] = {"up": (0, -1), "right": (1, 0), "down": (0, 1), "left": (-1, 0)}
ORDER = ("up", "right", "down", "left")  # clockwise
STYLES = ("exit_rusher", "backtracker", "right_turner", "random_walker")
PURPOSEFUL = frozenset({"exit_rusher", "backtracker"})


def step(cell: Cell, direction: str) -> Cell:
    dx, dy = DIRECTIONS[direction]
    return (cell[0] + dx, cell[1] + dy)


def direction_to(a: Cell, b: Cell) -> str:
    for name, (dx, dy) in DIRECTIONS.items():
        if (a[0] + dx, a[1] + dy) == b:
            return name
    raise ValueError(f"{a} and {b} are not adjacent")


def turn(direction: str, quarter_turns: int) -> str:
    return ORDER[(ORDER.index(direction) + quarter_turns) % 4]


def as_cell(value: Sequence[int]) -> Cell:
    return (value[0], value[1])


class Bot:
    """Base: the maze as the welcome message describes it."""

    style = ""

    def __init__(self, welcome: Mapping[str, Any], rng: random.Random) -> None:
        self.rng = rng
        self.graph: dict[Cell, list[Cell]] = walkable_graph(welcome["maze"]["grid"])
        exits = {e["id"]: as_cell(e["cell"]) for e in welcome["exits"]}
        self.goal: Cell = exits[welcome["active_exit"]]
        self.here: Cell = as_cell(welcome["player"])
        self.heading = "up"

    def act(self, state: Mapping[str, Any]) -> tuple[str | None, bool]:
        """The keys to hold for the next tick: a direction (or None) and Shift."""
        raise NotImplementedError

    def observe(self, state: Mapping[str, Any]) -> Cell | None:
        self.here = as_cell(state["player"])
        return None if state.get("minotaur") is None else as_cell(state["minotaur"])

    def open_ahead(self, direction: str, cells: int) -> bool:
        cell = self.here
        for _ in range(cells):
            cell = step(cell, direction)
            if cell not in self.graph:
                return False
        return True

    def downhill(self, distance: Mapping[Cell, int]) -> str | None:
        """The first direction, clockwise from up, that gets closer by ``distance``."""
        here = distance.get(self.here)
        if here is None:
            return None
        for name in ORDER:
            nxt = step(self.here, name)
            if distance.get(nxt, here) < here:
                return name
        return None


class ExitRusher(Bot):
    style = "exit_rusher"

    def __init__(self, welcome: Mapping[str, Any], rng: random.Random) -> None:
        super().__init__(welcome, rng)
        self.to_goal = g.bfs_distances(self.graph, self.goal)

    def act(self, state):
        self.observe(state)
        direction = self.downhill(self.to_goal)
        if direction is None:
            return None, False
        two = step(step(self.here, direction), direction)
        run = self.to_goal.get(two, 1 << 30) == self.to_goal[self.here] - 2  # straight stretch
        return direction, run


class Backtracker(Bot):
    style = "backtracker"
    DANGER = 8  # cells (walking distance): closer than this, turn back
    RETREAT_TICKS = 6
    AVOID_RADIUS = 3

    def __init__(self, welcome: Mapping[str, Any], rng: random.Random) -> None:
        super().__init__(welcome, rng)
        self.to_goal = g.bfs_distances(self.graph, self.goal)
        self.retreat = 0
        self.threat: Cell | None = None

    def act(self, state):
        minotaur = self.observe(state)
        if minotaur is not None:
            near = g.bfs_distances(self.graph, minotaur)
            if near.get(self.here, 1 << 30) < self.DANGER:
                self.threat, self.retreat = minotaur, self.RETREAT_TICKS
                self.to_goal = self._route_avoiding(minotaur)
        if self.retreat > 0 and self.threat is not None:
            self.retreat -= 1
            away = g.bfs_distances(self.graph, self.threat)
            options = [n for n in ORDER if step(self.here, n) in self.graph]
            best = max(options, key=lambda n: (away.get(step(self.here, n), 0), -ORDER.index(n)))
            return best, True
        return self.downhill(self.to_goal), False

    def _route_avoiding(self, threat: Cell) -> dict[Cell, int]:
        """Distances to the goal in the maze without the cells around the threat;
        the plain route if that leaves no way."""
        blocked = g.ball(self.graph, threat, self.AVOID_RADIUS) - {self.goal}
        detour = g.bfs_distances(g.induced_subgraph(self.graph, blocked), self.goal)
        return detour if self.here in detour else g.bfs_distances(self.graph, self.goal)


class RightTurner(Bot):
    style = "right_turner"

    def act(self, state):
        self.observe(state)
        for quarter in (1, 0, -1, 2):  # right, straight, left, back
            direction = turn(self.heading, quarter)
            if step(self.here, direction) in self.graph:
                self.heading = direction
                return direction, False
        return None, False


class RandomWalker(Bot):
    style = "random_walker"

    def act(self, state):
        self.observe(state)
        options = [d for d in ORDER if step(self.here, d) in self.graph]
        if not options:
            return None, False
        forward = [d for d in options if d != turn(self.heading, 2)]
        corridor = len(options) <= 2 and self.heading in options
        if corridor:
            choice = self.heading
        else:
            choice = self.rng.choice(forward or options)
        self.heading = choice
        return choice, False


BOTS: dict[str, Callable[[Mapping[str, Any], random.Random], Bot]] = {
    "exit_rusher": ExitRusher,
    "backtracker": Backtracker,
    "right_turner": RightTurner,
    "random_walker": RandomWalker,
}
