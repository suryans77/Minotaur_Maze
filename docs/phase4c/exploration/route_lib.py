"""Prototype: predict which way the player enters the safe zone of their exit.

An exit's *approaches* are the cells the Minotaur may stand on that touch the
exit's safe zone. Every way into the zone passes one of them, so "which
approach" is "which route family" at the scale that matters to an ambush.
"""
from __future__ import annotations

import math
from collections import Counter
from functools import cached_property

from mazecore import graph as g
from mazecore import track as tr
from mazecore.intercept import ExitPrediction, InterceptPolicy
from features.extract import FeatureExtractor

MAX_APPROACHES = 4
NAN = math.nan


def ordered(cells):
    return tuple(sorted(cells, key=lambda c: (c[1], c[0])))


class Approaches:
    def __init__(self, level):
        self.level = level
        self.maze = level.maze
        self.zones = level.safe_zones
        self.cells = {}
        self.to_approach = {}  # (exit, j) -> distances from approach j, zone of exit removed
        for e in sorted(self.zones):
            zone = self.zones[e]
            cells = ordered({n for c in zone for n in self.maze.graph[c] if n not in zone})
            assert len(cells) <= MAX_APPROACHES, (e, cells)
            self.cells[e] = cells
            outside = g.induced_subgraph(self.maze.graph, zone)
            for j, a in enumerate(cells):
                self.to_approach[(e, j)] = g.bfs_distances(outside, a)

    def walk(self, distances, start):
        """Downhill on ``distances`` from start, N/E/S/W tie-break (the bots' and
        the intercept's order)."""
        if start not in distances:
            return [start]
        route, here = [start], start
        while distances[here] > 0:
            here = next(n for n in self.maze.graph[here] if distances.get(n) == distances[here] - 1)
            route.append(here)
        return route

    def canonical(self, start, e):
        return self.walk(self.maze.exit_distances[e], start)

    def entry(self, cells, e):
        """Index of the approach of the last entry into exit e's zone along ``cells``."""
        zone = self.zones[e]
        for i in range(len(cells) - 1, 0, -1):
            if cells[i] in zone and cells[i - 1] not in zone:
                a = cells[i - 1]
                return self.cells[e].index(a) if a in self.cells[e] else None
        return None

    def via(self, start, e, j):
        """Route from start to approach j avoiding the zone, then into the exit."""
        if start in self.zones[e]:
            return self.canonical(start, e)
        first = self.walk(self.to_approach[(e, j)], start)
        if first[-1] != self.cells[e][j]:
            return self.canonical(start, e)
        return first + self.canonical(first[-1], e)[1:]

    @cached_property
    def prior(self):
        """Per exit: share of start cells whose canonical route enters by each approach."""
        out = {}
        for e in self.cells:
            votes = Counter(self.entry(self.canonical(s, e), e) for s in self.level.start_cells)
            n = len(self.level.start_cells)
            out[e] = [votes.get(j, 0) / n for j in range(len(self.cells[e]))]
        return out


def trajectory(game):
    cells = [tuple(game["start_cell"])]
    for s in game["steps"]:
        c = (s[1], s[2])
        p = cells[-1]
        if c == p:
            continue
        if abs(c[0] - p[0]) + abs(c[1] - p[1]) == 2 and (c[0] == p[0] or c[1] == p[1]):
            cells.append(((c[0] + p[0]) // 2, (c[1] + p[1]) // 2))
        cells.append(c)
    return cells


def route_label(game, ap: Approaches):
    e = game["active_exit"]
    cells = trajectory(game)
    if game.get("result") != "escaped":
        cells = cells + ap.canonical(cells[-1], e)[1:]
    return ap.entry(cells, e)


ROUTE_FEATURES = (
    "exit", "n_approaches", "ticks_elapsed", "has_obs", "ticks_since_obs", "last_heard",
    "last_x", "last_y", "minotaur_x", "minotaur_y", "dist_exit",
    *(f"{k}_a{j}" for j in range(MAX_APPROACHES) for k in ("dist", "detour", "d8", "dtrack", "mino", "canon", "prior")),
)


class RouteExtractor:
    def __init__(self, level, rules, ap: Approaches | None = None):
        self.ap = ap or Approaches(level)
        self.level = level
        self.region = level.minotaur_graph()
        self.mino = {}
        for e, cells in self.ap.cells.items():
            for j, a in enumerate(cells):
                self.mino[(e, j)] = g.bfs_distances(self.region, a)
        self.canon_cache = {}

    def canon_entry(self, cell, e):
        key = (cell, e)
        if key not in self.canon_cache:
            self.canon_cache[key] = self.ap.entry(self.ap.canonical(cell, e), e)
        return self.canon_cache[key]

    def extract(self, track, tick, minotaur, e):
        row = dict.fromkeys(ROUTE_FEATURES, NAN)
        cells = self.ap.cells[e]
        row["exit"] = float(e)
        row["n_approaches"] = float(len(cells))
        row["ticks_elapsed"] = float(tick - 1)
        row["has_obs"] = 1.0 if track else 0.0
        row["minotaur_x"], row["minotaur_y"] = map(float, minotaur)
        dist_exit = self.level.maze.exit_distances[e]
        for j in range(len(cells)):
            row[f"prior_a{j}"] = self.ap.prior[e][j]
            row[f"mino_a{j}"] = float(self.mino[(e, j)].get(minotaur, NAN))
        if track:
            last, first = track[-1], track[0]
            row["ticks_since_obs"] = float(tick - 1 - last.tick)
            row["last_heard"] = 1.0 if last.heard else 0.0
            row["last_x"], row["last_y"] = map(float, last.cell)
            row["dist_exit"] = float(dist_exit.get(last.cell, NAN))
            recent = next(s for s in track if s.tick >= last.tick - 8)
            canon = self.canon_entry(last.cell, e)
            for j in range(len(cells)):
                d = self.ap.to_approach[(e, j)]
                here = d.get(last.cell)
                row[f"dist_a{j}"] = NAN if here is None else float(here)
                row[f"detour_a{j}"] = NAN if here is None else float(here + 3 - dist_exit[last.cell])
                if recent is not last and here is not None and recent.cell in d:
                    row[f"d8_a{j}"] = float(here - d[recent.cell])
                if first is not last and here is not None and first.cell in d:
                    row[f"dtrack_a{j}"] = float(here - d[first.cell])
                row[f"canon_a{j}"] = 1.0 if canon == j else 0.0
        return [row[k] for k in ROUTE_FEATURES]


def route_rows(games, extractor, replay):
    rows, labels, weights = [], [], []
    for game in games:
        label = route_label(game, extractor.ap)
        if label is None:
            continue
        rg = replay(game)
        w = 1.0 / rg.ticks
        for tick in range(1, rg.ticks + 1):
            rows.append(extractor.extract(*rg.question(tick), rg.active_exit))
            labels.append(label)
            weights.append(w)
    s = len(weights) / sum(weights)
    return rows, labels, [w * s for w in weights]


def train_route(games, extractor, replay, rounds=300):
    import lightgbm as lgb
    import numpy as np
    rows, labels, weights = route_rows(games, extractor, replay)
    params = dict(objective="multiclass", num_class=MAX_APPROACHES, learning_rate=0.05, num_leaves=15,
                  min_data_in_leaf=40, feature_fraction=0.9, bagging_fraction=0.8, bagging_freq=1,
                  lambda_l2=1.0, seed=20261208, deterministic=True, force_row_wise=True, num_threads=2, verbose=-1)
    data = lgb.Dataset(np.asarray(rows, dtype=np.float64), label=labels, weight=weights,
                       feature_name=list(ROUTE_FEATURES))
    return lgb.train(params, data, num_boost_round=rounds)


class RoutePredictor:
    """Wraps an exit predictor; adds the predicted approach for the predicted exit."""

    def __init__(self, exit_predictor, booster, extractor):
        self.exit_predictor = exit_predictor
        self.booster = booster
        self.extractor = extractor
        self.model_version = exit_predictor.model_version
        self.last_approach = None

    def approach(self, track, tick, minotaur, e):
        import numpy as np
        n = len(self.extractor.ap.cells[e])
        if self.booster is None:  # canonical baseline
            if track:
                j = self.extractor.canon_entry(track[-1].cell, e)
            else:
                pr = self.extractor.ap.prior[e]
                j = max(range(n), key=lambda k: (pr[k], -k))
            return j
        p = self.booster.predict(np.asarray([self.extractor.extract(track, tick, minotaur, e)]), num_threads=1)[0]
        return max(range(n), key=lambda k: (p[k], -k))

    def predict(self, track, tick, minotaur):
        pred = self.exit_predictor.predict(track, tick, minotaur)
        self.last_approach = None
        if pred.exit is not None:
            j = self.approach(track, tick, minotaur, pred.exit)
            self.last_approach = (pred.exit, j)
        return pred


class RoutePolicy(InterceptPolicy):
    """InterceptPolicy whose player route goes by the predicted approach."""

    def __init__(self, level, rules, predictor: RoutePredictor):
        super().__init__(level, rules, predictor)
        self.ap = predictor.extractor.ap

    def player_route(self, start, exit_id):
        la = self.predictor.last_approach
        if la is not None and la[0] == exit_id and la[1] is not None:
            return self.ap.via(start, exit_id, la[1])
        return super().player_route(start, exit_id)

    def guard_point(self, track, exit_id):
        la = self.predictor.last_approach
        if la is not None and la[0] == exit_id and not track:
            return self.ap.cells[exit_id][la[1]]
        return super().guard_point(track, exit_id)
