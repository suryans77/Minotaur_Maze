"""The ML Minotaur's hunting (SRS 4.2: FR-M-01, FR-M-02, FR-M-03, FR-M-05).

Same three modes as the rule-based Minotaur (``mazecore.policy``); ``hunt``
and ``patrol`` differ:

=========  ==================================  ======================================
Mode       When                                ML behaviour
=========  ==================================  ======================================
chase      the player is in sight now          A* chase, exactly the rule-based move.
                                               The model plays no part (FR-M-01)
hunt       not in sight, a sighting or noise   interception (FR-M-02), below
           is recent (``memory_seconds``)
patrol     nothing recent (FR-M-03)            wait on the player's predicted path
                                               (Phase 4c), below
=========  ==================================  ======================================

**Interception (FR-M-02).** The exit predictor names the player's most likely
target exit. From the player's last known cell the Minotaur takes the
shortest walkable route to that exit, estimates how far along it the player
has got since they were last observed, and picks the first cell further on
that it can reach no later than the player: the interception point. It
moves there by A*. If it is already there, it walks back along the route
towards the player. If no cell of the route can be reached in time, it
waits at the last cell before the exit's safe zone, the last place it may
stand on the player's way out.

The estimate uses only what the Minotaur knows: the last observation, how
many ticks ago it was, and the settings' speeds. The player is assumed to
walk (``player.speed`` cells per tick): a noise means they ran on that one
tick, but running is the exception (sim bots run only on straight stretches
or when fleeing), and assuming it pushes the interception point past a
walking player. Measured in Phase 4 (``docs/PHASE4_GATE.md``).

**Guarding (Phase 4b).** With nothing recent the rule-based Minotaur cycles
the three exits. The player is always faster than the Minotaur
(``player.speed`` > ``minotaur.speed``), so it can only catch them from in
front, and a patrol that is at the wrong exit two times in three rarely is.
The ML Minotaur instead goes to the guard point of the predicted exit and
waits there, stepping off and back when the anti-camping limit (FR-G-09)
makes it move. The guard point is the last cell it may stand on before the
exit's safe zone on the player's shortest route: from the player's last
observed cell if it has observed them, otherwise the cell that ends the most
routes from the level's start cells (public: derived from the level and the
config). Measured in ``docs/PHASE4_GATE.md`` (Phase 4b). A predictor that
names no exit (the nearest-exit baseline before any observation) leaves the
rule-based patrol in place.

**Path prediction (Phase 4c).** Guarding is now the fallback. With nothing
recent, the ML Minotaur predicts the path the player is on, not only the exit,
and waits where it can meet them on it:

* *Before the first observation*: the candidate paths are the shortest routes
  from the level's start cells to their exits (under ``game.active_exit:
  furthest`` one exit per start, otherwise all three). The Minotaur knows its
  own start cell (its cell at tick 1, kept in memory as ``origin``), and the
  game only starts it ``min_start_distance`` from the player and within
  ``start_radius`` of the middle (FR-G-20), so only some start cells were
  possible. Each tick it also drops the paths on which the player, walking,
  would now be in its plain sight but is not seen (the start-cell indices
  left are kept as ``alive``). Each remaining path is weighted by the exit
  model's probability for its exit. It goes to the cell that carries the
  most weight among the cells it can reach no later than a walking player
  would (``path_plan``).
* *After an observation that is no longer recent*: the predicted path runs
  from the player's last observed cell to the predicted exit, and the
  Minotaur intercepts on it as while hunting: dead reckoning from the last
  observation, the first cell it can reach in time (``interception_point``).
  Only if none can be reached does it wait at the last cell before the safe
  zone, as in Phase 4b.

Measured in ``docs/PHASE4_GATE.md`` (Phase 4c).

**Predictions.** Every decision reports the predictor's ``predicted_exit``
and its confidence, in every mode, so live accuracy (FR-M-16) is measured on
exactly what offline scoring measures: the prediction available at each
tick. In ``chase`` the prediction is reported but never used to move. Every
decision carries the predictor's ``model_version`` (FR-M-05).

**Memory.** The rule-based memory, plus the ``"ml"`` key, which holds the
observation track (``mazecore.track``) and, for path prediction, ``origin``
(the Minotaur's start cell) and ``alive`` (indices into the level's start
cells still possible); a memory without them (a pod of an older build)
simply skips path prediction until the next game. The game server's FR-M-22 fallback
runs the rule-based policy, which passes ``"ml"`` through unchanged. What a
fallback decision observed is recovered from the rule-based ``known`` and
``known_tick`` on the next ML decision (as a sighting: the rule-based memory
does not record whether it was heard). That is the only place where serving
can differ from the offline replay, and only right after a fallback.

The predictor is injected (``ExitPredictor``), so this module has no ML
dependency: ``features.predictor`` provides the LightGBM one, and tests
provide fixed ones.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any, Protocol

from mazecore import graph as g
from mazecore import track as tr
from mazecore.maze import Cell, Level
from mazecore.perception import line_of_sight
from mazecore.policy import (
    EXTENSION_KEY,
    HUNT,
    PATROL,
    Decision,
    Observation,
    RuleBasedPolicy,
    direction_between,
)
from mazecore.settings import FURTHEST_EXIT, RuleSettings
from mazecore.spawn import eligible_minotaur_starts

ML_MEMORY_VERSION = 1
SIGHT_SLACK = 2  # cells: how far ahead of a walking estimate a player may be (sprints)


@dataclass(frozen=True)
class ExitPrediction:
    exit: int | None
    confidence: float | None
    # Per exit id, if the predictor has them: weights the candidate paths.
    probabilities: tuple[float, ...] | None = None


class ExitPredictor(Protocol):
    """Predicts the player's target exit from the observation track."""

    model_version: str

    def predict(self, track: tr.Track, tick: int, minotaur: Cell) -> ExitPrediction: ...


def read_track(memory: Mapping[str, Any] | None) -> tr.Track:
    """The observation track stored in a decision memory, reconciled with what
    a rule-based fallback decision may have observed since (module docstring)."""
    if not isinstance(memory, Mapping):
        return tr.EMPTY
    ext = memory.get(EXTENSION_KEY)
    track = tr.EMPTY
    if isinstance(ext, Mapping) and ext.get("v") == ML_MEMORY_VERSION:
        track = tr.parse(ext.get("track")) or tr.EMPTY
    known, known_tick = memory.get("known"), memory.get("known_tick")
    if (
        isinstance(known, list)
        and len(known) == 2
        and isinstance(known_tick, int)
        and not isinstance(known_tick, bool)
        and known_tick >= 0
        and (not track or known_tick > track[-1].tick)
    ):
        track = (*track, tr.Sighting((known[0], known[1]), known_tick, tr.SIGHTING))[-tr.TRACK_LENGTH :]
    return track


class InterceptPolicy:
    """The ML Minotaur for one level under one set of rule settings."""

    def __init__(self, level: Level, rules: RuleSettings, predictor: ExitPredictor) -> None:
        self.level = level
        self.rules = rules
        self.maze = level.maze
        self.predictor = predictor
        self.rule_based = RuleBasedPolicy(level, rules)

    @property
    def model_version(self) -> str:
        return self.predictor.model_version

    @cached_property
    def region(self) -> dict[Cell, list[Cell]]:
        return self.rule_based.region

    @cached_property
    def exit_cells(self) -> dict[int, Cell]:
        return {e.id: e.cell for e in self.maze.exits}

    # --- one decision ----------------------------------------------------------------

    def decide(self, obs: Observation) -> Decision:
        track = tr.observe(read_track(obs.memory), obs.tick, obs.sighting, obs.noise)
        base = self.rule_based.decide(obs)  # chase, patrol, recency and memory bookkeeping
        prediction = self.predictor.predict(track, obs.tick, obs.minotaur)
        memory = dict(base.memory)
        ext: dict[str, Any] = {"v": ML_MEMORY_VERSION, "track": tr.dump(track)}
        origin, alive = self.read_plan(obs)
        if origin is not None:
            alive = self.still_possible(alive, obs, track)
            ext["origin"], ext["alive"] = list(origin), list(alive)
        memory[EXTENSION_KEY] = ext

        move, intercept = base.move, None
        if base.mode == HUNT and prediction.exit is not None and track:
            here = obs.minotaur
            intercept = self.interception_point(here, track[-1], obs.tick, prediction.exit)
            nxt = self._approach(here, intercept, track[-1], obs.tick, prediction.exit)
            if nxt is None and obs.idle_ticks >= self.rules.max_idle_ticks:
                came_from = memory.get("came_from")
                nxt = self.rule_based.any_move(here, None if came_from is None else tuple(came_from))
            move = None if nxt is None else direction_between(here, nxt)
        elif base.mode == PATROL and prediction.exit is not None:
            here = obs.minotaur
            if track:
                intercept = self.interception_point(here, track[-1], obs.tick, prediction.exit)
            else:
                planned = None if origin is None else self.path_plan(here, obs.tick, alive, prediction)
                intercept = planned or self.guard_point(track, prediction.exit)
            nxt = None if here == intercept else self.rule_based.towards(here, intercept)
            if nxt is None and obs.idle_ticks >= self.rules.max_idle_ticks:
                came_from = memory.get("came_from")
                nxt = self.rule_based.any_move(here, None if came_from is None else tuple(came_from))
            move = None if nxt is None else direction_between(here, nxt)
        # Otherwise (chase) the rule-based move stands: the model plays no
        # part in a chase (FR-M-01).

        return Decision(
            move=move,
            mode=base.mode,
            predicted_exit=prediction.exit,
            memory=memory,
            model_version=self.model_version,
            exit_confidence=prediction.confidence,
            intercept_cell=intercept,
        )

    # --- interception geometry (FR-M-02) -----------------------------------------------

    def player_route(self, start: Cell, exit_id: int) -> list[Cell]:
        """The shortest walkable route from ``start`` to the exit: each step to the
        first neighbour, in the maze graph's fixed order, that is one closer."""
        distance = self.maze.exit_distances[exit_id]
        if start not in distance:
            return [start]
        route = [start]
        here = start
        while distance[here] > 0:
            here = next(n for n in self.maze.graph[here] if distance.get(n) == distance[here] - 1)
            route.append(here)
        return route

    def last_before_safe_zone(self, route: list[Cell]) -> Cell | None:
        """The last cell of ``route`` (after its first) that the Minotaur may stand
        on before the route enters cells it may not: the exit's safe zone."""
        last = None
        for cell in route[1:]:
            if cell not in self.region:
                break
            last = cell
        return last

    @cached_property
    def guard_points(self) -> dict[int, Cell]:
        """Per exit: the guard point of the most start-cell routes to it, ties to
        the first in (y, x) order; the rule-based patrol point if none has one."""
        points: dict[int, Cell] = {}
        for exit_id in sorted(self.exit_cells):
            votes = Counter(
                cell
                for start in self.level.start_cells
                if (cell := self.last_before_safe_zone(self.player_route(start, exit_id))) is not None
            )
            points[exit_id] = (
                min(votes, key=lambda c: (-votes[c], c[1], c[0]))
                if votes
                else self.rule_based.patrol_points[exit_id]
            )
        return points

    def guard_point(self, track: tr.Track, exit_id: int) -> Cell:
        """Where to wait for a player heading to ``exit_id`` (module docstring)."""
        if track:
            cell = self.last_before_safe_zone(self.player_route(track[-1].cell, exit_id))
            if cell is not None:
                return cell
        return self.guard_points[exit_id]

    # --- path prediction before the first observation (Phase 4c) ------------------------

    @cached_property
    def start_list(self) -> tuple[Cell, ...]:
        return tuple(self.level.start_cells)

    @cached_property
    def candidate_paths(self) -> dict[int, list[tuple[int, list[Cell]]]]:
        """Per start-cell index: (exit, shortest route) for every exit the rules
        may send a player starting there to."""
        paths: dict[int, list[tuple[int, list[Cell]]]] = {}
        for k, start in enumerate(self.start_list):
            if self.rules.active_exit == FURTHEST_EXIT:
                furthest = self.maze.furthest_exit(start)
                exits = sorted(self.exit_cells) if furthest is None else [furthest]
            else:
                exits = sorted(self.exit_cells)
            paths[k] = [(e, self.player_route(start, e)) for e in exits]
        return paths

    @cached_property
    def possible_starts(self) -> dict[Cell, tuple[int, ...]]:
        """Minotaur start cell -> indices of the player start cells the game
        could have paired it with (FR-G-20, ``mazecore.spawn``)."""
        out: dict[Cell, list[int]] = {}
        for k, start in enumerate(self.start_list):
            for cell in eligible_minotaur_starts(
                self.level, start, self.rules.min_start_distance, self.region, self.rules.start_radius
            ):
                out.setdefault(cell, []).append(k)
        return {cell: tuple(ks) for cell, ks in out.items()}

    def read_plan(self, obs: Observation) -> tuple[Cell | None, tuple[int, ...]]:
        """The Minotaur's start cell and the start cells still possible, from
        memory; at tick 1, its own cell and every start the game could pair it with."""
        if obs.tick == 1:
            return obs.minotaur, self.possible_starts.get(obs.minotaur, ())
        ext = obs.memory.get(EXTENSION_KEY) if isinstance(obs.memory, Mapping) else None
        if not isinstance(ext, Mapping):
            return None, ()
        origin, alive = ext.get("origin"), ext.get("alive")
        n = len(self.start_list)
        if not (
            isinstance(origin, list)
            and len(origin) == 2
            and all(isinstance(v, int) and not isinstance(v, bool) for v in origin)
            and isinstance(alive, list)
            and all(isinstance(k, int) and not isinstance(k, bool) and 0 <= k < n for k in alive)
        ):
            return None, ()
        return (origin[0], origin[1]), tuple(alive)

    def still_possible(self, alive: tuple[int, ...], obs: Observation, track: tr.Track) -> tuple[int, ...]:
        """Drop the start cells whose paths would put a walking player in the
        Minotaur's plain sight now, when it sees nothing. Never drops them all."""
        if track or obs.sighting is not None or obs.noise is not None:
            return alive
        here, seen_tick = obs.minotaur, obs.tick - 1
        low = math.floor(seen_tick * self.rules.player_speed)
        keep = []
        for k in alive:
            visible = False
            for _, route in self.candidate_paths[k]:
                ahead = route[min(low, len(route) - 1) : low + SIGHT_SLACK + 1] or route[-1:]
                if all(line_of_sight(self.maze, here, c, self.rules.sight_range) for c in ahead):
                    visible = True
                    break
            if not visible:
                keep.append(k)
        return tuple(keep) or alive

    def path_plan(
        self, here: Cell, tick: int, alive: tuple[int, ...], prediction: ExitPrediction
    ) -> Cell | None:
        """The cell on the most probable candidate paths that the Minotaur can
        reach no later than a walking player would; ``None`` if there is none.
        Ties go to the nearer cell, then to the first in (y, x) order."""
        reach = g.bfs_distances(self.region, here)
        player, minotaur = self.rules.player_speed, self.rules.speed
        progress = math.floor((tick - 1) * player)
        probabilities = prediction.probabilities
        score: dict[Cell, float] = {}
        for k in alive:
            for exit_id, route in self.candidate_paths[k]:
                weight = 1.0 if probabilities is None else float(probabilities[exit_id])
                for index in range(progress + 1, len(route)):
                    cell = route[index]
                    if cell not in self.region:
                        break  # the exit's safe zone
                    if cell in reach and reach[cell] / minotaur <= (index - progress) / player:
                        score[cell] = score.get(cell, 0.0) + weight
        if not score:
            return None
        return max(score, key=lambda c: (round(score[c], 9), -reach[c], -c[1], -c[0]))

    def player_speed(self, last: tr.Sighting) -> float:
        """Cells per tick the player is assumed to cover: walking (see above)."""
        return self.rules.player_speed

    def expected_progress(self, route: list[Cell], last: tr.Sighting, tick: int) -> int:
        """How many cells along ``route`` the player is expected to be by the end
        of ``tick``, having been observed at the end of ``last.tick``."""
        elapsed = tick - last.tick
        return min(len(route) - 1, math.floor(elapsed * self.player_speed(last)))

    def interception_point(self, here: Cell, last: tr.Sighting, tick: int, exit_id: int) -> Cell:
        route = self.player_route(last.cell, exit_id)
        progress = self.expected_progress(route, last, tick)
        reach = g.bfs_distances(self.region, here)
        player_speed = self.player_speed(last)
        minotaur_speed = self.rules.speed
        ambush: Cell | None = None
        for index in range(progress + 1, len(route)):
            cell = route[index]
            if cell not in self.region:
                break  # the exit's safe zone: the Minotaur can go no further
            ambush = cell
            if cell not in reach:
                continue
            if reach[cell] / minotaur_speed <= (index - progress) / player_speed:
                return cell
        if ambush is not None:
            return ambush
        return self.rule_based.nearest_enterable(route[min(progress, len(route) - 1)])

    def _approach(self, here: Cell, target: Cell, last: tr.Sighting, tick: int, exit_id: int) -> Cell | None:
        if here != target:
            nxt = self.rule_based.towards(here, target)
            if nxt is not None:
                return nxt
        # At the interception point: walk back along the route towards the player.
        route = self.player_route(last.cell, exit_id)
        expected = self.rule_based.nearest_enterable(route[self.expected_progress(route, last, tick)])
        return None if expected == here else self.rule_based.towards(here, expected)
