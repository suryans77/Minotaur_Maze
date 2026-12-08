"""Prototype ML Minotaur variants for route prediction (Phase 4c)."""
from __future__ import annotations

import dataclasses

from mazecore import graph as g
from mazecore.intercept import InterceptPolicy


class AvoidPolicy(InterceptPolicy):
    """Predicts that a player who has been seen routes around the place where
    they saw the Minotaur: the shortest route to the exit that keeps more than
    ``avoid`` steps from it (if there is one), else the shortest route.

    ``danger``: only a sighting within this many steps (walking) counts as one
    the player reacts to; None = every sighting."""

    def __init__(self, level, rules, predictor, avoid=3, danger=None):
        super().__init__(level, rules, predictor)
        self.avoid = avoid
        self.danger = danger
        self._threat = None
        self._cache = {}

    def decide(self, obs):
        ext = (obs.memory or {}).get("ml") or {}
        threat = ext.get("threat")
        threat = tuple(threat) if threat else None
        if obs.sighting is not None:
            close = self.danger is None or g.bfs_distances(self.maze.graph, obs.minotaur).get(obs.sighting, 1 << 30) < self.danger
            if close:
                threat = obs.minotaur
        self._threat = threat
        d = super().decide(obs)
        mem = dict(d.memory)
        ml = dict(mem["ml"])
        if threat is not None:
            ml["threat"] = list(threat)
        mem["ml"] = ml
        return dataclasses.replace(d, memory=mem)

    def detour(self, threat, exit_id):
        key = (threat, exit_id)
        if key not in self._cache:
            exit_cell = self.exit_cells[exit_id]
            blocked = g.ball(self.maze.graph, threat, self.avoid) - {exit_cell}
            self._cache[key] = (blocked, g.bfs_distances(g.induced_subgraph(self.maze.graph, blocked), exit_cell))
        return self._cache[key]

    def player_route(self, start, exit_id):
        if self._threat is None:
            return super().player_route(start, exit_id)
        blocked, dist = self.detour(self._threat, exit_id)
        if start in blocked or start not in dist:
            return super().player_route(start, exit_id)
        route, here = [start], start
        while dist[here] > 0:
            here = next(n for n in self.maze.graph[here] if dist.get(n) == dist[here] - 1)
            route.append(here)
        return route


class Guard4b(InterceptPolicy):
    """The committed policy with path prediction switched off: the Phase 4b
    behaviour (with nothing recent, wait at the guard point of the predicted
    exit). For before/after comparisons with the same model."""

    def read_plan(self, obs):
        return None, ()

    def decide(self, obs):
        from mazecore.intercept import read_track
        from mazecore.policy import PATROL, direction_between
        d = super().decide(obs)
        if d.mode != PATROL or d.predicted_exit is None:
            return d
        here = obs.minotaur
        target = self.guard_point(read_track(d.memory), d.predicted_exit)
        nxt = None if here == target else self.rule_based.towards(here, target)
        if nxt is None and obs.idle_ticks >= self.rules.max_idle_ticks:
            came = d.memory.get("came_from")
            nxt = self.rule_based.any_move(here, None if came is None else tuple(came))
        return dataclasses.replace(d, move=None if nxt is None else direction_between(here, nxt), intercept_cell=target)
