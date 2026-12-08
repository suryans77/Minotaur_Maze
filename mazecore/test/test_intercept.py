"""The ML Minotaur's hunting (FR-M-01, FR-M-02, FR-M-03, FR-M-05, FR-G-05,
FR-G-09) and the observation track it keeps in memory, on the committed level,
with fixed predictors standing in for the model."""

from __future__ import annotations

import json
import random

import pytest

from mazecore import graph as g
from mazecore import track as tr
from mazecore.decision_api import MAX_MEMORY_BYTES, memory_size
from mazecore.intercept import ExitPrediction, InterceptPolicy, read_track
from mazecore.movement import IllegalMove, minotaur_destination
from mazecore.policy import CHASE, EXTENSION_KEY, HUNT, PATROL, Observation, RuleBasedPolicy


class FixedPredictor:
    model_version = "model-42"

    def __init__(self, exit_id: int | None = 0, confidence: float | None = 0.9) -> None:
        self.exit_id, self.confidence = exit_id, confidence
        self.calls = 0

    def predict(self, track, tick, minotaur):
        self.calls += 1
        return ExitPrediction(self.exit_id, self.confidence)


def obs(tick=1, minotaur=None, idle=0, sighting=None, noise=None, memory=None) -> Observation:
    return Observation(tick, minotaur, idle, sighting, noise, memory)


@pytest.fixture
def rule_based(level, rules) -> RuleBasedPolicy:
    return RuleBasedPolicy(level, rules)


def far_cell(policy, cell, at_least=12):
    distance = g.bfs_distances(policy.region, cell) if cell in policy.region else {}
    return next(c for c in sorted(policy.region) if distance.get(c, 99) >= at_least)


def test_chase_is_the_rule_based_chase(level, rules, rule_based):
    """FR-M-01: in sight, the move is exactly the rule-based A* move."""
    policy = InterceptPolicy(level, rules, FixedPredictor(2))
    rng = random.Random(1)
    region, walkable = sorted(policy.region), sorted(level.maze.walkable)
    for _ in range(50):
        o = obs(tick=rng.randrange(1, 300), minotaur=rng.choice(region), sighting=rng.choice(walkable))
        ml, rb = policy.decide(o), rule_based.decide(o)
        assert ml.mode == rb.mode == CHASE
        assert ml.move == rb.move
        assert ml.intercept_cell is None
        assert (ml.predicted_exit, ml.model_version) == (2, "model-42")  # FR-M-05


def test_patrol_guards_the_predicted_exit_without_a_path_prediction(level, rules):
    """Phase 4b, the fallback since Phase 4c: nothing observed and no path
    prediction (no start cell in memory), the ML Minotaur heads for the guard
    point of the predicted exit: the last cell it may stand on before the
    exit's safe zone."""
    safe = level.all_safe_cells
    for exit_id in range(3):
        policy = InterceptPolicy(level, rules, FixedPredictor(exit_id))
        guard = policy.guard_points[exit_id]
        assert guard in policy.region
        assert any(n in safe for n in level.maze.graph[guard]), "next to the safe zone"
        reach = g.bfs_distances(policy.region, guard)
        for here in sorted(policy.region)[::25]:
            decision = policy.decide(obs(tick=2, minotaur=here))  # no memory: no start cell known
            assert decision.mode == PATROL and decision.predicted_exit == exit_id
            assert decision.intercept_cell == guard and decision.model_version == "model-42"
            if here != guard:
                assert reach[decision.move.step(here)] < reach[here]


def test_guard_point_follows_the_last_observation(level, rules):
    """The guard point (the fallback) is on the shortest route from where the
    player was last observed."""
    policy = InterceptPolicy(level, rules, FixedPredictor(1))
    seen_at = level.start_cells[0]
    track = (tr.Sighting(seen_at, 5, tr.SIGHTING),)
    route = policy.player_route(seen_at, 1)
    guard = policy.guard_point(track, 1)
    assert guard in route and guard in policy.region
    assert route[route.index(guard) + 1] not in policy.region  # the next step enters the safe zone


def test_after_an_old_observation_it_meets_the_player_on_the_predicted_path(level, rules):
    """Phase 4c: with an observation that is no longer recent, the Minotaur does
    not wait at the end of the safe zone: it intercepts on the predicted path
    from the last observed cell, ahead of where a walking player would be by
    now, as while hunting."""
    checked = 0
    for exit_id in range(3):
        policy = InterceptPolicy(level, rules, FixedPredictor(exit_id))
        for seen_at in level.start_cells:
            here = far_cell(policy, seen_at)
            memory = RuleBasedPolicy(level, rules).decide(obs(tick=6, minotaur=here, sighting=seen_at)).memory
            late = 5 + rules.memory_ticks + 1  # the first tick it is no longer recent
            decision = policy.decide(obs(tick=late, minotaur=here, memory=memory))
            assert decision.mode == PATROL
            last = tr.Sighting(seen_at, 5, tr.SIGHTING)
            assert decision.intercept_cell == policy.interception_point(here, last, late, exit_id)
            route = policy.player_route(seen_at, exit_id)
            progress = policy.expected_progress(route, last, late)
            if progress + 1 >= len(route) or route[progress + 1] not in policy.region:
                continue  # a walking player would be at the safe zone by now (the hunt's fallback)
            assert decision.intercept_cell in route and decision.intercept_cell in policy.region
            assert route.index(decision.intercept_cell) > progress
            checked += decision.intercept_cell != policy.guard_point((last,), exit_id)
    assert checked > 0  # it often meets them before the safe zone


def _start_cases(policy):
    """Minotaur start cells, each with the player start cells it can be paired with."""
    return sorted(policy.possible_starts.items())


def test_possible_player_starts_follow_the_start_rules(level, rules):
    """Phase 4c: from its own start cell the Minotaur knows which player starts
    the game could have paired it with (FR-G-20): at least min_start_distance
    away by path, and itself within start_radius of the middle."""
    from mazecore.spawn import maze_centre

    policy = InterceptPolicy(level, rules, FixedPredictor(0))
    centre = maze_centre(level.maze)
    cases = _start_cases(policy)
    assert cases
    for minotaur, ks in cases:
        assert ((minotaur[0] - centre[0]) ** 2 + (minotaur[1] - centre[1]) ** 2) ** 0.5 <= rules.start_radius
        distance = g.bfs_distances(level.maze.graph, minotaur)
        possible = {level.start_cells[k] for k in ks}
        assert possible == {s for s in level.start_cells if distance[s] >= rules.min_start_distance}
    assert any(len(ks) < len(level.start_cells) for _, ks in cases)  # the start cell is evidence


def test_before_any_observation_it_waits_on_a_predicted_path(level, rules):
    """Phase 4c: at tick 1 it remembers its start cell and the possible player
    starts, and heads for a cell on one of their paths (the shortest route
    from the start to its furthest exit) that it can reach no later than a
    walking player."""
    policy = InterceptPolicy(level, rules, FixedPredictor(0))
    for minotaur, ks in _start_cases(policy)[::7]:
        decision = policy.decide(obs(tick=1, minotaur=minotaur))
        ext = decision.memory[EXTENSION_KEY]
        assert ext["origin"] == list(minotaur)
        assert set(ext["alive"]) <= set(ks) and ext["alive"]
        target = decision.intercept_cell
        on = [
            (k, route)
            for k in ext["alive"]
            for exit_id, route in policy.candidate_paths[k]
            if target in route
        ]
        assert on and target in policy.region
        reach = g.bfs_distances(policy.region, minotaur)
        assert any(reach[target] / rules.speed <= route.index(target) / rules.player_speed for _, route in on)
        for k, route in on:
            assert route[0] == level.start_cells[k]
            assert level.maze.exit_cells.index(route[-1]) == level.maze.furthest_exit(route[0])
        # The next decision carries the plan on from memory.
        nxt = policy.decide(obs(tick=2, minotaur=minotaur, memory=json.loads(json.dumps(decision.memory))))
        assert nxt.memory[EXTENSION_KEY]["origin"] == list(minotaur)
        assert set(nxt.memory[EXTENSION_KEY]["alive"]) <= set(ext["alive"])


def test_paths_it_would_see_the_player_on_are_dropped(level, rules):
    """Phase 4c: a path on which a walking player would now be in plain sight,
    while the Minotaur sees nothing, is no longer possible; but the set of
    possible starts is never emptied."""
    import math

    policy = InterceptPolicy(level, rules, FixedPredictor(0))
    dropped = 0
    for k in range(len(level.start_cells)):
        ((_, route),) = policy.candidate_paths[k]
        for tick in range(2, 200):
            low = math.floor((tick - 1) * rules.player_speed)
            ahead = route[low : low + 3]
            if len(ahead) == 3 and (len({c[0] for c in ahead}) == 1 or len({c[1] for c in ahead}) == 1):
                left = policy.still_possible((k,), obs(tick=tick, minotaur=ahead[0]), ())
                assert left == (k,)  # the only one: kept
                others = tuple(j for j in range(len(level.start_cells)) if j != k)
                left = policy.still_possible((k, *others), obs(tick=tick, minotaur=ahead[0]), ())
                assert k not in left
                dropped += 1
                break
    assert dropped > 0
    # Seeing or hearing the player stops the filtering: the track takes over.
    noise = obs(tick=5, minotaur=level.start_cells[0], noise=level.start_cells[1])
    assert policy.still_possible((0, 1), noise, ()) == (0, 1)


def test_paths_are_weighted_by_the_exit_probabilities(level, rules):
    """Phase 4c: a path whose exit the model gives no weight does not pull the
    Minotaur, when a weighted path offers a cell it can reach in time."""

    class Weighted(FixedPredictor):
        def predict(self, track, tick, minotaur):
            return ExitPrediction(0, 1.0, (1.0, 0.0, 0.0))

    policy = InterceptPolicy(level, rules, Weighted())
    checked = 0
    for minotaur, ks in _start_cases(policy):
        to_zero = [k for k in ks if policy.candidate_paths[k][0][0] == 0]
        planned = policy.path_plan(minotaur, 1, ks, ExitPrediction(0, 1.0, (1.0, 0.0, 0.0)))
        only = policy.path_plan(minotaur, 1, tuple(to_zero), ExitPrediction(0, 1.0, (1.0, 0.0, 0.0)))
        if only is not None:
            assert any(planned in route for k in to_zero for _, route in policy.candidate_paths[k])
            checked += 1
    assert checked > 0


def test_the_guard_waits_then_steps_off_at_the_idle_limit(level, rules):
    """FR-G-09: it may wait at the guard point, but never longer than the limit."""
    policy = InterceptPolicy(level, rules, FixedPredictor(1))
    guard = policy.guard_points[1]
    assert policy.decide(obs(minotaur=guard, idle=0)).move is None
    forced = policy.decide(obs(minotaur=guard, idle=rules.max_idle_ticks))
    assert forced.move is not None
    minotaur_destination(level, guard, forced.move, rules.max_idle_ticks, rules.max_idle_ticks)  # legal


def test_patrol_without_a_prediction_is_the_rule_based_patrol(level, rules, rule_based):
    """FR-M-03: a predictor that names no exit leaves the rule-based patrol."""
    policy = InterceptPolicy(level, rules, FixedPredictor(None, None))
    for here in sorted(policy.region)[::40]:
        ml, rb = policy.decide(obs(minotaur=here)), rule_based.decide(obs(minotaur=here))
        assert ml.mode == rb.mode == PATROL and ml.move == rb.move and ml.intercept_cell is None


def test_hunt_intercepts_ahead_on_the_route_to_the_predicted_exit(level, rules):
    """FR-M-02: the interception point lies on the route from the last known
    cell to the predicted exit, ahead of the player's expected progress,
    outside the safe zones, and the Minotaur moves towards it."""
    checked = 0
    for exit_id in range(3):
        policy = InterceptPolicy(level, rules, FixedPredictor(exit_id))
        for heard_at in sorted(level.start_cells):
            here = far_cell(policy, heard_at, 8)
            decision = policy.decide(obs(tick=11, minotaur=here, noise=heard_at))  # heard, end of tick 10
            assert decision.mode == HUNT and decision.predicted_exit == exit_id
            route = policy.player_route(heard_at, exit_id)
            target = decision.intercept_cell
            assert target in route and target in policy.region
            last = tr.Sighting(heard_at, 10, tr.NOISE)
            assert route.index(target) > policy.expected_progress(route, last, 11)
            if decision.move is not None and here != target:
                nxt = decision.move.step(here)
                reach = g.bfs_distances(policy.region, target)
                assert reach[nxt] < reach[here]
            checked += 1
    assert checked == 3 * len(level.start_cells)


def test_hunt_without_a_prediction_is_the_rule_based_hunt(level, rules, rule_based):
    policy = InterceptPolicy(level, rules, FixedPredictor(None, None))
    heard_at = level.start_cells[0]
    here = far_cell(policy, heard_at, 8)
    ml = policy.decide(obs(tick=11, minotaur=here, noise=heard_at))
    rb = rule_based.decide(obs(tick=11, minotaur=here, noise=heard_at))
    assert ml.mode == HUNT and ml.move == rb.move and ml.intercept_cell is None


def test_every_decision_is_legal_small_and_versioned(level, rules):
    """Fuzz on the committed level: never a wall, never a safe zone (FR-G-05),
    never standing still past the anti-camping limit (FR-G-09), intercept
    points never inside a safe zone, memory within 4 KB, version every time."""
    rng = random.Random(11)
    safe = level.all_safe_cells
    for exit_id in (0, 1, 2, None):
        policy = InterceptPolicy(level, rules, FixedPredictor(exit_id))
        region, walkable = sorted(policy.region), sorted(level.maze.walkable)
        # Start on a Minotaur start cell, so path prediction (Phase 4c) is fuzzed too.
        here, memory = sorted(policy.possible_starts)[exit_id or 0], None
        for tick in range(1, 500):
            idle = rng.choice([0, 1, rules.max_idle_ticks, rules.max_idle_ticks + 2])
            roll = rng.random()
            sighting = rng.choice(walkable) if roll < 0.1 else None
            noise = rng.choice(walkable) if 0.1 <= roll < 0.3 else None
            decision = policy.decide(obs(tick, here, idle, sighting, noise, memory))
            try:
                nxt = minotaur_destination(level, here, decision.move, idle, rules.max_idle_ticks)
            except IllegalMove as exc:  # pragma: no cover
                pytest.fail(f"tick {tick}: illegal move {decision}: {exc}")
            assert decision.intercept_cell is None or decision.intercept_cell not in safe
            assert decision.model_version == "model-42"
            assert memory_size(decision.memory) <= MAX_MEMORY_BYTES
            memory = json.loads(json.dumps(decision.memory))
            here = nxt if rng.random() < 0.85 else rng.choice(region)


def test_the_rule_based_fallback_passes_the_ml_memory_through(level, rules, rule_based):
    """FR-M-22: a fallback decision keeps the ML Minotaur's track, and what the
    fallback observed is recovered on the next ML decision."""
    policy = InterceptPolicy(level, rules, FixedPredictor(0))
    region = sorted(policy.region)
    a, b = level.start_cells[0], level.start_cells[1]
    first = policy.decide(obs(tick=5, minotaur=region[3], noise=a))
    assert first.memory[EXTENSION_KEY]["track"] == [[a[0], a[1], 4, tr.NOISE]]
    fallback = rule_based.decide(obs(tick=6, minotaur=region[3], sighting=b, memory=first.memory))
    assert fallback.memory[EXTENSION_KEY] == first.memory[EXTENSION_KEY]  # untouched
    assert read_track(fallback.memory) == (tr.Sighting(a, 4, tr.NOISE), tr.Sighting(b, 5, tr.SIGHTING))
    again = policy.decide(obs(tick=7, minotaur=region[3], memory=fallback.memory))
    assert again.memory[EXTENSION_KEY]["track"][-1] == [b[0], b[1], 5, tr.SIGHTING]


def test_a_phase_2_memory_still_parses(rule_based, level):
    """Memories without the extension are exactly the Phase 2 format."""
    here = sorted(rule_based.region)[7]
    plain = rule_based.decide(obs(tick=3, minotaur=here, noise=level.start_cells[0])).memory
    assert EXTENSION_KEY not in plain
    assert rule_based.decide(obs(tick=4, minotaur=here, memory=plain)).memory["known"] == plain["known"]
    # Any other extra key is still an unrecognised memory: it starts afresh.
    assert rule_based.decide(obs(tick=4, minotaur=here, memory={**plain, "junk": 1})).memory["known"] is None


def test_track_observe_and_round_trip():
    track = tr.observe(tr.EMPTY, 1, (1, 1), None)
    assert track == (tr.Sighting((1, 1), 0, tr.SIGHTING),)
    assert tr.observe(track, 2, None, None) == track
    track = tr.observe(track, 3, None, (2, 1))
    assert track[-1] == tr.Sighting((2, 1), 2, tr.NOISE)
    assert tr.observe(track, 3, (5, 5), None) == track  # the same tick twice is recorded once
    for tick in range(4, 40):
        track = tr.observe(track, tick, (tick, 1), None)
    assert len(track) == tr.TRACK_LENGTH and track[-1].tick == 38
    assert tr.parse(tr.dump(track)) == track
    for bad in ("x", [[1, 1, 0]], [[1, 1, 5, 0], [1, 1, 4, 0]], [[1, 1, 0, 7]], [[True, 1, 0, 0]]):
        assert tr.parse(bad) is None
    with pytest.raises(ValueError):
        tr.observe(tr.EMPTY, 0, None, None)
