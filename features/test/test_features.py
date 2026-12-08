"""Shared feature extraction (FR-M-23): timing, leakage, train/serve identity."""

from __future__ import annotations

import json
import math
import random

import pytest
from mazecore import track as tr
from mazecore.intercept import ExitPrediction, InterceptPolicy
from mazecore.policy import Observation

from features.extract import FeatureExtractor
from features.replay import ReplayError, checkpoint_tick, replay_game, replay_knowledge
from features.schema import FEATURE_NAMES, schema_description, schema_fingerprint


def same(a: list[float], b: list[float]) -> bool:
    """Equal feature rows, NaN equal to NaN."""
    return len(a) == len(b) and all(
        (math.isnan(x) and math.isnan(y)) or x == y for x, y in zip(a, b, strict=True)
    )


def random_game(level, rng: random.Random, ticks: int, see: float = 0.15, hear: float = 0.2):
    """A synthetic logged game: game_start and step events on walkable cells,
    with random sightings and noises and a Minotaur on cells it may stand on.
    Only the logged fields matter here."""
    cells = sorted(level.maze.walkable)
    region = sorted(level.minotaur_graph())
    game_start = {
        "event": "game_start",
        "game_id": "g",
        "active_exit": rng.randrange(3),
        "start_cell": list(rng.choice(cells)),
        "minotaur_seen": rng.random() < 0.5,
        "minotaur_start": list(rng.choice(region)),
    }
    steps = []
    for tick in range(1, ticks + 1):
        x, y = rng.choice(cells)
        mx, my = rng.choice(region)
        roll = rng.random()
        steps.append(
            {
                "event": "step",
                "tick": tick,
                "x": x,
                "y": y,
                "minotaur_seen": roll < see,
                "minotaur_heard": see <= roll < see + hear or (roll < see and rng.random() < 0.3),
                "minotaur_x": mx,
                "minotaur_y": my,
                # Logged but never an input: the hidden position's distances.
                "dist_to_exits": [rng.randrange(40) for _ in range(3)],
            }
        )
    return game_start, steps


def questions(knowledge):
    return [
        (track, tick, knowledge.minotaur[tick - 1]) for tick, track in enumerate(knowledge.tracks, start=1)
    ]


def test_schema_is_stable_and_unique():
    assert len(FEATURE_NAMES) == len(set(FEATURE_NAMES)) == 27
    assert schema_description()["names"] == list(FEATURE_NAMES)
    assert len(schema_fingerprint()) == 16 and schema_fingerprint() == schema_fingerprint()
    for forbidden in ("active", "bot", "source", "true", "dist_to_exits", "style"):
        assert not any(forbidden in name for name in FEATURE_NAMES)


def test_nothing_observed_gives_game_time_and_own_position_only(level, rules):
    here = sorted(level.minotaur_graph())[0]
    row = FeatureExtractor(level, rules).extract(tr.EMPTY, 17, here)
    values = dict(zip(FEATURE_NAMES, row, strict=True))
    assert values["ticks_elapsed"] == 16 and values["has_obs"] == 0 and values["obs_count"] == 0
    assert (values["minotaur_x"], values["minotaur_y"]) == here
    known = {"ticks_elapsed", "has_obs", "obs_count", "minotaur_x", "minotaur_y"} | {
        f"minotaur_dist_exit_{i}" for i in range(3)
    }
    assert all(math.isnan(values[n]) for n in FEATURE_NAMES if n not in known)  # missing, never guessed


def test_observed_features(level, rules):
    ex = FeatureExtractor(level, rules)
    a, b = sorted(level.maze.walkable)[10], sorted(level.maze.walkable)[40]
    here = sorted(level.minotaur_graph())[5]
    track = (tr.Sighting(a, 3, tr.SIGHTING), tr.Sighting(b, 9, tr.NOISE))
    v = dict(zip(FEATURE_NAMES, ex.extract(track, 15, here), strict=True))
    assert (v["last_x"], v["last_y"]) == b and (v["first_x"], v["first_y"]) == a
    assert v["ticks_since_obs"] == 14 - 9 and v["last_heard"] == 1 and v["heard_share"] == 0.5
    assert v["obs_recent"] == (1.0 if 5 < rules.memory_ticks else 0.0)
    for i in range(3):
        d = level.maze.exit_distances[i]
        assert v[f"dist_exit_{i}"] == d[b]
        assert v[f"d8_exit_{i}"] == d[b] - d[a]  # a is within 8 ticks of b
        assert v[f"dtrack_exit_{i}"] == d[b] - d[a]
        assert v[f"minotaur_dist_exit_{i}"] == d[here]
    assert v["nearest_exit"] == ex.nearest_exit(b)


def test_change_over_last_8_ticks_ignores_older_observations(level, rules):
    ex = FeatureExtractor(level, rules)
    cells = sorted(level.maze.walkable)
    here = sorted(level.minotaur_graph())[0]
    old, mid, new = cells[5], cells[50], cells[90]
    track = (tr.Sighting(old, 1, 0), tr.Sighting(mid, 20, 0), tr.Sighting(new, 25, 0))
    v = dict(zip(FEATURE_NAMES, ex.extract(track, 30, here), strict=True))
    d0 = level.maze.exit_distances[0]
    assert v["d8_exit_0"] == d0[new] - d0[mid]
    assert v["dtrack_exit_0"] == d0[new] - d0[old]
    lone_track = (tr.Sighting(old, 1, 0), tr.Sighting(new, 25, 0))
    lone = dict(zip(FEATURE_NAMES, ex.extract(lone_track, 30, here), strict=True))
    assert math.isnan(lone["d8_exit_0"])  # one observation in the window: no change measured


def test_observation_timing(level):
    """A sighting at the end of tick t is known to the decision for tick t + 1,
    and so is the Minotaur's cell at the end of tick t."""
    cells = sorted(level.maze.walkable)
    region = sorted(level.minotaur_graph())
    start = {"start_cell": list(cells[0]), "minotaur_seen": True, "minotaur_start": list(region[0])}

    def step(tick, cell, seen, heard, minotaur):
        return {
            "tick": tick,
            "x": cell[0],
            "y": cell[1],
            "minotaur_seen": seen,
            "minotaur_heard": heard,
            "minotaur_x": minotaur[0],
            "minotaur_y": minotaur[1],
        }

    steps = [
        step(1, cells[1], False, False, region[1]),
        step(2, cells[2], False, True, region[2]),
        step(3, cells[3], True, True, region[3]),
        step(4, cells[4], False, False, region[4]),
    ]
    knowledge = replay_knowledge(start, steps)
    tracks = knowledge.tracks
    assert tracks[0] == (tr.Sighting(cells[0], 0, tr.SIGHTING),)  # tick 1 knows game start
    assert tracks[1] == tracks[0]  # tick 1 observed nothing
    assert tracks[2][-1] == tr.Sighting(cells[2], 2, tr.NOISE)
    assert tracks[3][-1] == tr.Sighting(cells[3], 3, tr.SIGHTING)  # a sighting wins over a noise
    assert len(tracks) == 4  # tick 4's own observation is known to nobody yet
    assert knowledge.minotaur == (region[0], region[1], region[2], region[3])


def test_replay_rejects_gaps_and_missing_cells(level):
    start = {"start_cell": [1, 1], "minotaur_seen": False, "minotaur_start": [3, 3]}
    with pytest.raises(ReplayError):
        replay_knowledge(start, [{"tick": 2, "x": 1, "y": 1, "minotaur_x": 3, "minotaur_y": 3}])
    with pytest.raises(ReplayError):
        replay_knowledge(start, [{"tick": 1, "x": 1, "y": 1}])  # no Minotaur cell logged
    with pytest.raises(ReplayError):
        replay_game([{"event": "step", "tick": 1, "x": 1, "y": 1}])


def test_checkpoints_follow_appendix_b():
    assert [checkpoint_tick(p, 4) for p in (10, 20, 30, 50, 100)] == [1, 1, 2, 2, 4]
    assert checkpoint_tick(50, 451) == 226


def test_hidden_positions_and_the_active_exit_never_change_features(level, rules):
    """No leakage (SRS 4.6): change everything the Minotaur did not observe and
    the label, keep what it observed: every feature row is identical."""
    ex = FeatureExtractor(level, rules)
    rng = random.Random(3)
    start, steps = random_game(level, rng, 120)
    other_cells = sorted(level.maze.walkable)
    altered_steps = []
    for step in steps:
        s = dict(step)
        if not (s["minotaur_seen"] or s["minotaur_heard"]):
            s["x"], s["y"] = rng.choice(other_cells)  # a different hidden position
        s["dist_to_exits"] = [0, 0, 0]
        altered_steps.append(s)
    altered_start = {**start, "active_exit": (start["active_exit"] + 1) % 3}
    a = questions(replay_knowledge(start, steps))
    b = questions(replay_knowledge(altered_start, altered_steps))
    for qa, qb in zip(a, b, strict=True):
        assert same(ex.extract(*qa), ex.extract(*qb))


class RecordingPredictor:
    """Records what the serving policy passes to its predictor."""

    model_version = "model-test"

    def __init__(self) -> None:
        self.seen: list[tuple[tr.Track, int, tuple[int, int]]] = []

    def predict(self, track, tick, minotaur):
        self.seen.append((track, tick, minotaur))
        return ExitPrediction(0, 0.5)


def test_serving_and_training_build_identical_features(level, rules):
    """FR-M-23: the live ML Minotaur, carrying its track in memory through JSON
    round trips as the stateless API does, gives its predictor exactly what
    the offline replay rebuilds from the logged events, tick by tick, and so
    the same feature rows."""
    ex = FeatureExtractor(level, rules)
    for seed in range(5):
        rng = random.Random(seed)
        start, steps = random_game(level, rng, 200)
        predictor = RecordingPredictor()
        policy = InterceptPolicy(level, rules, predictor)
        memory = None
        sighting = tuple(start["start_cell"]) if start["minotaur_seen"] else None
        noise = None
        here = tuple(start["minotaur_start"])
        for tick, step in enumerate(steps, start=1):
            decision = policy.decide(Observation(tick, here, 0, sighting, noise, memory))
            memory = json.loads(json.dumps(decision.memory))  # over the wire and back
            cell = (step["x"], step["y"])
            sighting = cell if step["minotaur_seen"] else None
            noise = cell if step["minotaur_heard"] else None
            here = (step["minotaur_x"], step["minotaur_y"])  # where the game put it
        offline = questions(replay_knowledge(start, steps))
        assert predictor.seen == offline
        for served, replayed in zip(predictor.seen, offline, strict=True):
            assert same(ex.extract(*served), ex.extract(*replayed))
