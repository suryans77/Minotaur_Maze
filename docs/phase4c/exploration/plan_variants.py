"""Phase 4c prototype: before the first observation, predict the player's path
from the possible start cells and wait on it.

Under game.active_exit: furthest each start cell has one exit and (for a player
taking a shortest route) one path. The Minotaur knows its own start cell, so it
knows which player starts were possible (min_start_distance, start_radius).
Each possible path is weighted by
  * uniform (``weights="uniform"``), or
  * the exit model's probability for that path's exit (``weights="ml"``);
and paths the Minotaur should already have seen the player on, but did not,
are dropped (``eliminate=True``). It then goes to the cell that the most
probable paths pass where it can be no later than the player.
"""
from __future__ import annotations

import dataclasses
import math
from functools import cached_property

from mazecore import graph as g
from mazecore.intercept import InterceptPolicy
from mazecore.perception import line_of_sight
from mazecore.policy import PATROL, direction_between
from mazecore.spawn import eligible_minotaur_starts


class PlanPolicy(InterceptPolicy):
    def __init__(self, level, rules, predictor, weights="ml", eliminate=True, slack=2):
        super().__init__(level, rules, predictor)
        self.weights = weights
        self.eliminate = eliminate
        self.slack = slack  # cells of lead the player may have over a walking estimate (sprints)

    @cached_property
    def start_list(self):
        return list(self.level.start_cells)

    @cached_property
    def possible_from(self):
        """Minotaur start cell -> the player start cells it is compatible with."""
        out = {}
        for s in self.start_list:
            for m in eligible_minotaur_starts(self.level, s, self.rules.min_start_distance, self.region,
                                              self.rules.start_radius):
                out.setdefault(m, []).append(s)
        return out

    @cached_property
    def paths(self):
        return {s: (self.maze.furthest_exit(s), self.player_route(s, self.maze.furthest_exit(s)))
                for s in self.start_list}

    def exit_probs(self, track, tick, here):
        pred = self.predictor
        if self.weights == "ml" and hasattr(pred, "probabilities"):
            return list(pred.probabilities([pred.extractor.extract(track, tick, here)])[0])
        return [1.0, 1.0, 1.0]

    def decide(self, obs):
        d = super().decide(obs)
        mem = dict(d.memory)
        ml = dict(mem["ml"])
        prev = (obs.memory or {}).get("ml") or {}
        origin = prev.get("origin")
        if prev.get("alive") is not None:
            ml["alive"] = prev["alive"]
        if origin is None and obs.tick == 1:
            origin = list(obs.minotaur)
        if origin is None:
            return d
        origin = tuple(origin)
        alive = ml.get("alive")
        if alive is None:
            alive = [self.start_list.index(s) for s in self.possible_from.get(origin, [])]
        ml["origin"] = list(origin)
        here = obs.minotaur
        has_track = bool(ml.get("track"))
        vp, vm = self.rules.player_speed, self.rules.speed
        # Drop paths on which the player would now be in plain sight but is not seen.
        if self.eliminate and not has_track and obs.sighting is None and obs.noise is None:
            seen_tick = obs.tick - 1
            keep = []
            for k in alive:
                s = self.start_list[k]
                _, route = self.paths[s]
                lo = math.floor(seen_tick * vp)
                hi = min(len(route) - 1, lo + self.slack)
                visible = all(line_of_sight(self.maze, here, route[min(i, len(route) - 1)], self.rules.sight_range)
                              for i in range(lo, hi + 1))
                if not visible:
                    keep.append(k)
            alive = keep or alive
        ml["alive"] = alive
        mem["ml"] = ml
        d = dataclasses.replace(d, memory=mem)
        if d.mode != PATROL or has_track or not alive:
            return d
        probs = self.exit_probs((), obs.tick, here)
        reach = g.bfs_distances(self.region, here)
        progress = math.floor((obs.tick - 1) * vp)
        score = {}
        for k in alive:
            s = self.start_list[k]
            e, route = self.paths[s]
            w = probs[e]
            for i in range(progress + 1, len(route)):
                c = route[i]
                if c not in self.region:
                    break
                if c in reach and reach[c] / vm <= (i - progress) / vp:
                    score[c] = score.get(c, 0) + w
        if not score:
            return d
        target = max(score, key=lambda c: (round(score[c], 9), -reach[c], -c[1], -c[0]))
        nxt = self.rule_based.towards(here, target) if here != target else None
        if nxt is None and obs.idle_ticks >= self.rules.max_idle_ticks:
            came = mem.get("came_from")
            nxt = self.rule_based.any_move(here, None if came is None else tuple(came))
        move = None if nxt is None else direction_between(here, nxt)
        return dataclasses.replace(d, move=move, intercept_cell=target)


class MeetPlanPolicy(PlanPolicy):
    """PlanPolicy that, with a stale observation, intercepts on the predicted
    path from the last observed cell (dead reckoning, as while hunting)
    instead of waiting where the path enters the safe zone."""

    def decide(self, obs):
        self._here, self._tick = obs.minotaur, obs.tick
        return super().decide(obs)

    def guard_point(self, track, exit_id):
        if track:
            return self.interception_point(self._here, track[-1], self._tick, exit_id)
        return super().guard_point(track, exit_id)


class StartShare(InterceptPolicy):
    """Committed policy whose exit prediction is the model's probabilities times
    the share of still-possible player starts per exit (prototype)."""

    def __init__(self, level, rules, predictor, alpha=1.0, smooth=0.5, only_untracked=False):
        super().__init__(level, rules, predictor)
        self.alpha, self.smooth, self.only_untracked = alpha, smooth, only_untracked
        inner = predictor
        outer = self

        class Wrapped:
            model_version = inner.model_version

            def predict(self, track, tick, minotaur):
                p = inner.predict(track, tick, minotaur)
                alive = outer._alive
                if alive is None or p.probabilities is None or (outer.only_untracked and track):
                    return p
                counts = [outer.smooth] * 3
                for k in alive:
                    for e, _ in outer.candidate_paths[k]:
                        counts[e] += 1
                q = [p.probabilities[i] * counts[i] ** outer.alpha for i in range(3)]
                z = sum(q)
                q = tuple(v / z for v in q)
                best = max(range(3), key=lambda i: (q[i], -i))
                from mazecore.intercept import ExitPrediction
                return ExitPrediction(best, round(q[best], 4), q)

        self.predictor = Wrapped()

    def decide(self, obs):
        from mazecore import track as tr
        from mazecore.intercept import read_track
        origin, alive = self.read_plan(obs)
        self._alive = None
        if origin is not None:
            track = tr.observe(read_track(obs.memory), obs.tick, obs.sighting, obs.noise)
            self._alive = self.still_possible(alive, obs, track)
        return super().decide(obs)
