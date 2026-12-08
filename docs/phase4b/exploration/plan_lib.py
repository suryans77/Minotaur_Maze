"""Prototype: before any observation, plan an interception over the possible player starts."""
import math
from functools import cached_property
from mazecore import graph as g
from mazecore.intercept import InterceptPolicy, read_track
from mazecore.policy import PATROL, Decision, direction_between
from mazecore.spawn import eligible_minotaur_starts
from app.rules import Rules
from mazecore.settings import FURTHEST_EXIT
import guard_lib

class PlanPolicy(guard_lib.GuardPolicy):
    @cached_property
    def starts(self):
        out = {}
        rules = Rules(self.level, self.rules)
        for s in self.level.start_cells:
            elig = set(eligible_minotaur_starts(self.level, s, self.rules.min_start_distance, self.region, self.rules.start_radius))
            out[s] = elig
        return out

    def routes_for(self, s, exit_probs):
        return [(e, p, self.player_route(s, e)) for e, p in exit_probs]

    def posterior(self, origin):
        w = {s: 1 / len(el) for s, el in self.starts.items() if origin in el}
        z = sum(w.values()) or 1
        return {s: v / z for s, v in w.items()}

    def exit_probs(self, s, predicted):
        if self.rules.active_exit == FURTHEST_EXIT:
            return [(Rules(self.level, self.rules).furthest_exit(s), 1.0)]
        return [(predicted, 1.0)]

    def plan(self, here, origin, tick, predicted):
        post = self.posterior(origin)
        if not post:
            return None
        reach = g.bfs_distances(self.region, here)
        vm, vp = self.rules.speed, self.rules.player_speed
        progress = math.floor((tick - 1) * vp)
        score = {}
        for s, ps in post.items():
            for e, pe, route in self.routes_for(s, self.exit_probs(s, predicted)):
                for i in range(progress + 1, len(route)):
                    c = route[i]
                    if c not in self.region:
                        break
                    if c in reach and reach[c] / vm <= (i - progress) / vp:
                        score[c] = score.get(c, 0) + ps * pe
        if not score:
            return None
        return max(score, key=lambda c: (round(score[c], 9), -reach[c], -c[1], -c[0]))

    def decide(self, obs):
        d = super().decide(obs)
        mem = dict(d.memory); ext = dict(mem.get("ml") or {})
        origin = ext.get("origin")
        if origin is None and obs.tick == 1:
            origin = list(obs.minotaur)
        if origin is not None:
            ext["origin"] = origin; mem["ml"] = ext
        track = read_track(d.memory)
        if d.mode != PATROL or track or origin is None:
            return Decision(move=d.move, mode=d.mode, predicted_exit=d.predicted_exit, memory=mem,
                            model_version=d.model_version, exit_confidence=d.exit_confidence, intercept_cell=d.intercept_cell)
        here = obs.minotaur
        target = self.plan(here, tuple(origin), obs.tick, d.predicted_exit) or self.guard_point(track, d.predicted_exit)
        nxt = self.rule_based.towards(here, target) if here != target else None
        if nxt is None and obs.idle_ticks >= self.rules.max_idle_ticks:
            came = mem.get("came_from")
            nxt = self.rule_based.any_move(here, None if came is None else tuple(came))
        move = None if nxt is None else direction_between(here, nxt)
        return Decision(move=move, mode=d.mode, predicted_exit=d.predicted_exit, memory=mem,
                        model_version=d.model_version, exit_confidence=d.exit_confidence, intercept_cell=target)
