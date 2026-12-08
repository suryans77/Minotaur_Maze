"""Prototype: the ML Minotaur guards the predicted exit when it would patrol."""
from collections import Counter
from functools import cached_property
from mazecore.intercept import InterceptPolicy, ML_MEMORY_VERSION, read_track
from mazecore.policy import PATROL, HUNT, EXTENSION_KEY, Decision, direction_between
from mazecore import track as tr

class GuardPolicy(InterceptPolicy):
    @cached_property
    def guard_points(self):
        """Per exit: the cell the Minotaur may stand on that is last before the
        exit's safe zone on the most start-cell routes to it."""
        out = {}
        for e in self.exit_cells:
            votes = Counter()
            for s in self.level.start_cells:
                route = self.player_route(s, e)
                last = None
                for c in route[1:]:
                    if c not in self.region:
                        break
                    last = c
                if last is not None:
                    votes[last] += 1
            out[e] = min(votes, key=lambda c: (-votes[c], c[1], c[0])) if votes else self.rule_based.patrol_points[e]
        return out

    def guard_point(self, track, exit_id):
        if track:
            route = self.player_route(track[-1].cell, exit_id)
            last = None
            for c in route[1:]:
                if c not in self.region:
                    break
                last = c
            if last is not None:
                return last
        return self.guard_points[exit_id]

    def decide(self, obs):
        d = super().decide(obs)
        if d.mode != PATROL or d.predicted_exit is None:
            return d
        track = read_track(d.memory)
        here = obs.minotaur
        target = self.guard_point(track, d.predicted_exit)
        nxt = self.rule_based.towards(here, target) if here != target else None
        if nxt is None and obs.idle_ticks >= self.rules.max_idle_ticks:
            came = d.memory.get("came_from")
            nxt = self.rule_based.any_move(here, None if came is None else tuple(came))
        move = None if nxt is None else direction_between(here, nxt)
        return Decision(move=move, mode=d.mode, predicted_exit=d.predicted_exit, memory=d.memory,
                        model_version=d.model_version, exit_confidence=d.exit_confidence, intercept_cell=target)
