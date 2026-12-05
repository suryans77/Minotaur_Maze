"""The rule-based Minotaur (SRS 4.2, FR-M-01, FR-M-03, FR-M-18, FR-G-05, FR-G-09).

Toy maze (mazecore.testing), safe-zone radius 1, exits 0 at (1,1) and 1 at (7,5)::

    #########  y0
    #E......#  y1
    #.##.##.#  y2
    #.......#  y3
    #.#.#.#.#  y4
    #......E#  y5
    #########  y6
"""

from __future__ import annotations

import random

import pytest

from mazecore.decision_api import MAX_MEMORY_BYTES, memory_size
from mazecore.movement import Direction, IllegalMove, minotaur_destination
from mazecore.policy import (
    CHASE,
    HUNT,
    MODEL_VERSION,
    PATROL,
    Observation,
    RuleBasedPolicy,
    last_resort_move,
)
from mazecore.testing import TOY_RULES


@pytest.fixture
def policy(toy_level) -> RuleBasedPolicy:
    return RuleBasedPolicy(toy_level, TOY_RULES)


def obs(tick=1, minotaur=(3, 3), idle=0, sighting=None, noise=None, memory=None) -> Observation:
    return Observation(
        tick=tick, minotaur=minotaur, idle_ticks=idle, sighting=sighting, noise=noise, memory=memory
    )


def test_patrol_points_are_just_outside_each_safe_zone(policy, toy_level):
    assert policy.patrol_points == ((3, 1), (7, 3))
    assert not set(policy.patrol_points) & toy_level.all_safe_cells


def test_chase_moves_along_a_shortest_route_to_the_player(policy):
    decision = policy.decide(obs(minotaur=(3, 3), sighting=(5, 3)))
    assert (decision.mode, decision.move) == (CHASE, Direction.RIGHT)
    assert decision.model_version == MODEL_VERSION == "rule-based"


def test_chase_targets_the_edge_of_a_safe_zone_never_inside(policy, toy_level):
    # Player inside exit 0's safe zone at (2, 1); nearest cell the Minotaur may enter is (3, 1).
    here = (3, 3)
    for tick in range(1, 6):
        decision = policy.decide(obs(tick=tick, minotaur=here, sighting=(2, 1)))
        assert decision.mode == CHASE
        if decision.move is None:
            break
        here = minotaur_destination(toy_level, here, decision.move, 0, TOY_RULES.max_idle_ticks)
    assert here == (3, 1)


def test_hunt_heads_for_the_last_noise(policy):
    decision = policy.decide(obs(tick=5, minotaur=(3, 3), noise=(3, 5)))
    assert (decision.mode, decision.move) == (HUNT, Direction.DOWN)
    assert decision.memory["known"] == [3, 5]
    assert decision.memory["known_tick"] == 4  # observed at the end of the previous tick


def test_hunt_keeps_searching_after_arriving(policy):
    first = policy.decide(obs(tick=5, minotaur=(3, 3), noise=(3, 5)))
    arrived = policy.decide(obs(tick=7, minotaur=(3, 5), memory=first.memory))
    assert arrived.mode == HUNT
    assert arrived.move is not None


def test_memory_expires_into_patrol(policy):
    """TOY_RULES.memory_seconds = 0.5 s = 5 ticks (FR-M-03)."""
    seen = policy.decide(obs(tick=2, minotaur=(3, 3), noise=(3, 5))).memory  # known at end of tick 1
    assert policy.decide(obs(tick=6, minotaur=(3, 3), memory=seen)).mode == HUNT  # 4 ticks later
    assert policy.decide(obs(tick=7, minotaur=(3, 3), memory=seen)).mode == PATROL  # 5 ticks later


def test_patrol_cycles_through_every_patrol_point(policy, toy_level):
    here, memory, visited = (5, 3), None, set()
    for tick in range(1, 40):
        decision = policy.decide(obs(tick=tick, minotaur=here, memory=memory))
        assert decision.mode == PATROL
        memory = decision.memory
        here = minotaur_destination(toy_level, here, decision.move, 0, TOY_RULES.max_idle_ticks)
        visited.add(here)
    assert set(policy.patrol_points) <= visited


def test_anti_camping_forces_a_move(policy):
    """At the edge of a safe zone with the player inside, the chase would stand
    still; at the idle limit it must move instead (FR-G-09)."""
    camping = policy.decide(obs(minotaur=(3, 1), sighting=(2, 1), idle=0))
    assert camping.move is None
    forced = policy.decide(obs(minotaur=(3, 1), sighting=(2, 1), idle=TOY_RULES.max_idle_ticks))
    assert forced.move is not None


def test_predicted_exit_is_the_nearest_exit_from_the_last_known_cell(policy):
    assert policy.decide(obs()).predicted_exit is None  # never seen or heard
    assert policy.decide(obs(sighting=(3, 1))).predicted_exit == 0  # 2 from exit 0
    assert policy.decide(obs(sighting=(7, 3))).predicted_exit == 1  # 2 from exit 1


def test_predicted_exit_remembers_an_old_observation(policy):
    memory = policy.decide(obs(tick=2, sighting=(3, 1))).memory
    later = policy.decide(obs(tick=100, minotaur=(5, 3), memory=memory))
    assert later.mode == PATROL
    assert later.predicted_exit == 0  # "however old"


def test_ties_go_to_the_lowest_exit_id(policy, toy_level):
    distance = toy_level.maze.exit_distances
    tie = next(c for c in sorted(toy_level.maze.walkable) if distance[0][c] == distance[1][c])
    assert policy.nearest_exit(tie) == 0


@pytest.mark.parametrize("memory", [{"v": 99}, {"v": 1, "known": "x"}, {"junk": True}, {"v": 1}])
def test_an_unrecognised_memory_starts_afresh(policy, memory):
    assert policy.decide(obs(memory=memory)).memory == policy.decide(obs(memory=None)).memory


def test_decisions_are_deterministic(policy):
    o = obs(tick=9, minotaur=(5, 3), noise=(7, 1))
    assert policy.decide(o) == policy.decide(o)


def test_refuses_a_cell_the_minotaur_cannot_stand_on(policy):
    with pytest.raises(ValueError):
        policy.decide(obs(minotaur=(1, 1)))  # an exit, inside a safe zone


def test_every_decision_on_the_real_level_is_legal_and_small(level, rules):
    """Fuzz: random observations on the committed level never yield an illegal move."""
    policy = RuleBasedPolicy(level, rules)
    rng = random.Random(7)
    region = sorted(policy.region)
    walkable = sorted(level.maze.walkable)
    memory = None
    here = region[0]
    for tick in range(1, 600):
        idle = rng.choice([0, 1, rules.max_idle_ticks, rules.max_idle_ticks + 1])
        roll = rng.random()
        sighting = rng.choice(walkable) if roll < 0.2 else None
        noise = rng.choice(walkable) if 0.2 <= roll < 0.35 else None
        decision = policy.decide(
            obs(tick=tick, minotaur=here, idle=idle, sighting=sighting, noise=noise, memory=memory)
        )
        try:
            nxt = minotaur_destination(level, here, decision.move, idle, rules.max_idle_ticks)
        except IllegalMove as exc:  # pragma: no cover - the assertion message is the point
            pytest.fail(f"tick {tick}: illegal move {decision}: {exc}")
        assert memory_size(decision.memory) <= MAX_MEMORY_BYTES
        memory = decision.memory
        here = nxt if rng.random() < 0.8 else rng.choice(region)  # sometimes teleport, as after a fallback


def test_last_resort_takes_the_first_legal_direction(toy_level):
    # From (3, 1): up (3, 0) is a wall, right (4, 1) is floor. Left (2, 1) would be a safe zone.
    assert last_resort_move(toy_level, (3, 1)) == Direction.RIGHT
    # From (2, 3): up (2, 2) is a wall, right (3, 3) is floor.
    assert last_resort_move(toy_level, (2, 3)) == Direction.RIGHT
    # From (1, 3): up (1, 2) is a safe zone, right (2, 3) is floor.
    assert last_resort_move(toy_level, (1, 3)) == Direction.RIGHT
