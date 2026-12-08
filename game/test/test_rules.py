"""Game rules tick by tick: exits, starts, catches, wins, noise, sight
(FR-G-03, FR-G-05 to FR-G-09, FR-G-11, FR-G-17). Toy maze in conftest.py."""

from __future__ import annotations

import random
from dataclasses import replace

import pytest
from conftest import TOY_RULES
from mazecore.movement import Direction, IllegalMove, PlayerInput
from mazecore.settings import load_rule_settings

from app.rules import GameOver, GameState, Outcome, Rules

UP, RIGHT, DOWN, LEFT = Direction.UP, Direction.RIGHT, Direction.DOWN, Direction.LEFT
STAY = PlayerInput()


def walk(direction: Direction) -> PlayerInput:
    return PlayerInput(direction=direction)


def run(direction: Direction) -> PlayerInput:
    return PlayerInput(direction=direction, running=True)


@pytest.fixture
def rules(toy_level) -> Rules:
    return Rules(toy_level, TOY_RULES)


def state(player, minotaur, active_exit=1, idle=0) -> GameState:
    return GameState(
        tick=0,
        player=player,
        minotaur=minotaur,
        active_exit=active_exit,
        start_cell=player,
        minotaur_idle_ticks=idle,
    )


# --- win and loss (FR-G-11) ---------------------------------------------------------------


def test_reaching_the_active_exit_wins(rules):
    new, report = rules.step(state((5, 5), (3, 3)), run(RIGHT), DOWN)
    assert report.player_path == ((6, 5), (7, 5))
    assert new.outcome is report.outcome is Outcome.ESCAPED
    assert new.player == (7, 5)
    assert new.minotaur == (3, 3)  # the game ended before the Minotaur moved


def test_an_inactive_exit_is_just_a_cell(rules):
    new, _ = rules.step(state((2, 1), (5, 3), active_exit=1), walk(LEFT), LEFT)
    assert new.player == (1, 1)
    assert new.outcome is Outcome.ONGOING


def test_minotaur_moving_onto_the_player_catches(rules):
    new, report = rules.step(state((3, 3), (4, 3)), STAY, LEFT)
    assert report.outcome is new.outcome is Outcome.CAUGHT
    assert new.catch_cell == (3, 3)


def test_player_walking_into_the_minotaur_is_caught(rules):
    new, _ = rules.step(state((3, 3), (4, 3)), walk(RIGHT), RIGHT)
    assert new.outcome is Outcome.CAUGHT
    assert new.catch_cell == new.player == (4, 3)
    assert new.minotaur == (4, 3)  # the Minotaur's own move was not applied


def test_swapping_cells_is_a_catch(rules):
    """They would pass each other between (3, 3) and (4, 3)."""
    new, _ = rules.step(state((3, 3), (4, 3)), walk(RIGHT), LEFT)
    assert new.outcome is Outcome.CAUGHT
    assert new.catch_cell == (4, 3)


def test_running_through_the_minotaur_stops_at_it(rules):
    new, report = rules.step(state((3, 3), (4, 3)), run(RIGHT), UP)
    assert report.player_path == ((4, 3),)
    assert new.outcome is Outcome.CAUGHT and new.catch_cell == (4, 3)


def test_paths_that_do_not_meet_are_not_a_catch(rules):
    """The player runs (3,3) -> (5,3) while the Minotaur moves (5,5) -> (4,5)."""
    new, _ = rules.step(state((3, 3), (5, 5)), run(RIGHT), LEFT)
    assert new.outcome is Outcome.ONGOING
    assert (new.player, new.minotaur) == ((5, 3), (4, 5))


def test_player_in_a_safe_zone_cannot_be_caught(rules):
    """FR-G-05: the Minotaur next to the zone cannot step in."""
    s = state((6, 5), (5, 5), active_exit=0)
    with pytest.raises(IllegalMove, match="safe zone"):
        rules.step(s, STAY, RIGHT)
    new, _ = rules.step(s, STAY, LEFT)
    assert new.outcome is Outcome.ONGOING


def test_no_steps_after_the_game_ends(rules):
    over, _ = rules.step(state((3, 3), (4, 3)), STAY, LEFT)
    with pytest.raises(GameOver):
        rules.step(over, STAY, LEFT)


# --- Minotaur legality within a tick ---------------------------------------------------------


def test_illegal_minotaur_move_changes_nothing(rules):
    s = state((3, 3), (5, 3))
    with pytest.raises(IllegalMove):
        rules.step(s, walk(RIGHT), UP)  # (5, 2) is a wall
    assert s.player == (3, 3) and s.tick == 0  # state is immutable; nothing advanced


def test_anti_camping_counts_consecutive_idle_ticks(rules):
    """TOY_RULES: 0.3 s at 10 ticks/s = at most 3 ticks standing still (FR-G-09)."""
    s = state((1, 3), (5, 3))
    for expected_idle in (1, 2, 3):
        s, _ = rules.step(s, STAY, None)
        assert s.minotaur_idle_ticks == expected_idle
    with pytest.raises(IllegalMove, match="still"):
        rules.step(s, STAY, None)
    s, _ = rules.step(s, STAY, RIGHT)
    assert s.minotaur_idle_ticks == 0
    s, _ = rules.step(s, STAY, None)
    assert s.minotaur_idle_ticks == 1


def test_tick_counter_advances(rules):
    s, _ = rules.step(state((1, 3), (5, 3)), STAY, RIGHT)
    s, _ = rules.step(s, STAY, LEFT)
    assert s.tick == 2


# --- noise (FR-G-07) ---------------------------------------------------------------------------


def test_running_makes_noise_where_the_player_ends(rules):
    _, report = rules.step(state((1, 3), (7, 1)), run(RIGHT), LEFT)
    assert report.noise_at == (3, 3)


def test_walking_is_silent(rules):
    _, report = rules.step(state((1, 3), (5, 3)), walk(RIGHT), LEFT)
    assert report.noise_at is None and not report.minotaur_heard


def test_running_into_a_wall_is_silent(rules):
    _, report = rules.step(state((3, 3), (5, 5)), run(UP), LEFT)
    assert report.player_path == ()
    assert report.noise_at is None


def test_minotaur_hears_a_run_within_the_radius(rules):
    # Player runs (1,3) -> (3,3); Minotaur moves (7,1) -> (6,1). Walking distance
    # from (3,3) to (6,1) is 5 <= 6.
    _, report = rules.step(state((1, 3), (7, 1)), run(RIGHT), LEFT)
    assert report.minotaur_heard


def test_minotaur_out_of_earshot_does_not_hear(rules):
    far = Rules(rules.level, replace(TOY_RULES, hearing_radius=2))
    _, report = far.step(state((1, 3), (7, 1)), run(RIGHT), LEFT)
    assert report.noise_at == (3, 3)
    assert not report.minotaur_heard


def test_through_walls_hearing_uses_the_straight_line(rules):
    # (3,3) to (6,1): 5 cells along the corridors, about 3.6 in a straight line.
    corridors = Rules(rules.level, replace(TOY_RULES, hearing_radius=4))
    _, report = corridors.step(state((1, 3), (7, 1)), run(RIGHT), LEFT)
    assert not report.minotaur_heard
    walls = Rules(rules.level, replace(TOY_RULES, hearing_radius=4, through_walls=True))
    _, report = walls.step(state((1, 3), (7, 1)), run(RIGHT), LEFT)
    assert report.minotaur_heard


# --- sight (FR-G-08) -----------------------------------------------------------------------------


def test_sight_is_reported_after_both_moves(rules):
    # Player (1,3) -> (2,3), Minotaur (4,1) -> (4,2): different row and column.
    s, report = rules.step(state((1, 3), (4, 1)), walk(RIGHT), DOWN)
    assert not report.in_sight
    # Minotaur (4,2) -> (4,3): now in the player's row, with (3,3) clear between them.
    _, report = rules.step(s, STAY, DOWN)
    assert report.in_sight


def test_sight_range_setting_is_applied(rules):
    short = Rules(rules.level, replace(TOY_RULES, sight_range=2))
    _, report = short.step(state((1, 3), (6, 3)), STAY, LEFT)  # 4 cells apart after the move
    assert not report.in_sight
    _, report = rules.step(state((1, 3), (6, 3)), STAY, LEFT)
    assert report.in_sight


# --- game start (FR-G-03, FR-G-17) on the committed level -------------------------------------


@pytest.fixture(scope="module")
def real_rules(level) -> Rules:
    return Rules(level, load_rule_settings())


@pytest.fixture(scope="module")
def minotaur_start(level):
    return min(level.maze.walkable - level.all_safe_cells - set(level.start_cells))


def test_random_active_exit_varies_across_100_games(level, minotaur_start):
    """game.active_exit: random (FR-G-03 as written)."""
    chooser = Rules(level, replace(load_rule_settings(), active_exit="random"))
    rng = random.Random(816)
    exits = [chooser.new_game(rng, minotaur_start).active_exit for _ in range(100)]
    assert set(exits) == {0, 1, 2}


def test_furthest_active_exit_is_the_exit_furthest_from_the_start(real_rules, level, minotaur_start):
    """game.active_exit: furthest (the committed rule, Phase 4b)."""
    assert real_rules.settings.active_exit == "furthest"
    distances = level.maze.exit_distances
    rng = random.Random(816)
    for _ in range(100):
        game = real_rules.new_game(rng, minotaur_start)
        to_exit = {e.id: distances[e.id][game.start_cell] for e in level.maze.exits}
        assert to_exit[game.active_exit] == max(to_exit.values())
    # On the committed level (Phase 4c) the twelve start cells are shared out
    # evenly: each exit is the furthest exit of four of them.
    furthest = [real_rules.furthest_exit(s) for s in level.start_cells]
    assert sorted(furthest) == [0] * 4 + [1] * 4 + [2] * 4
    assert furthest == [level.maze.furthest_exit(s) for s in level.start_cells]  # one rule, two places


def test_furthest_exit_ties_go_to_the_lowest_id(toy_level):
    rules = Rules(toy_level, replace(TOY_RULES, active_exit="furthest"))
    # (4, 3) is 5 steps from exit 0 at (1, 1) and 5 from exit 1 at (7, 5).
    distances = toy_level.maze.exit_distances
    assert distances[0][(4, 3)] == distances[1][(4, 3)]
    assert rules.furthest_exit((4, 3)) == 0
    assert rules.furthest_exit((1, 3)) == 1


def test_random_exit_draws_keep_their_order_for_seed_reproducibility(level, minotaur_start):
    """With active_exit: random the exit is drawn before the start cell, as before
    the setting existed, so an old seed still gives the same game."""
    rules = Rules(level, replace(load_rule_settings(), active_exit="random"))
    rng, expected = random.Random(42), random.Random(42)
    exit_id = expected.choice(sorted(e.id for e in level.maze.exits))
    start = expected.choice(level.start_cells)
    assert rules.choose_exit_and_start(rng) == (exit_id, start)


def test_start_cell_varies_and_is_always_a_valid_start(real_rules, level, minotaur_start):
    rng = random.Random(816)
    starts = [real_rules.new_game(rng, minotaur_start).player for _ in range(100)]
    assert set(starts) <= set(level.start_cells)
    assert len(set(starts)) == len(level.start_cells)  # all 10 used in 100 games


def test_new_game_is_reproducible_with_a_seed(real_rules, minotaur_start):
    a = real_rules.new_game(random.Random(5), minotaur_start)
    b = real_rules.new_game(random.Random(5), minotaur_start)
    assert a == b
    assert a.tick == 0 and a.outcome is Outcome.ONGOING and a.start_cell == a.player


def test_new_game_rejects_a_bad_minotaur_start(real_rules, level):
    rng = random.Random(1)
    safe_cell = next(iter(level.all_safe_cells))
    with pytest.raises(ValueError):
        real_rules.new_game(rng, safe_cell)
    with pytest.raises(ValueError):
        real_rules.new_game(rng, (0, 0))  # border wall
