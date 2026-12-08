"""The session engine (SRS 3, FR-G-18 to FR-G-20, FR-M-22, Appendices B, D, E).

Toy maze (mazecore.testing), safe-zone radius 1::

    #########  y0
    #E......#  y1   exit 0 at (1,1); safe zone {(1,1), (2,1), (1,2)}
    #.##.##.#  y2
    #.......#  y3
    #.#.#.#.#  y4
    #......E#  y5   exit 1 at (7,5); safe zone {(7,5), (6,5), (7,4)}
    #########  y6
"""

from __future__ import annotations

import random
from dataclasses import replace

import pytest
from conftest import TOY_RULES, EventStream
from mazecore.buildinfo import BuildInfo
from mazecore.decision_api import DecisionRequest, DecisionResponse
from mazecore.eventlog import EventLog
from mazecore.movement import Direction, PlayerInput
from mazecore.policy import RuleBasedPolicy

from app.rules import MoveSchedule, Rules
from app.session import AppliedDecision, DecisionOutcome, GameSession

STILL = PlayerInput(None, False)


@pytest.fixture
def stream() -> EventStream:
    return EventStream()


def make_session(level, stream, rules=TOY_RULES, seed=1, bot_style=None, **state) -> GameSession:
    events = EventLog("game", BuildInfo("5", "c", "none"), stream=stream, model_version=lambda: "rule-based")
    session = GameSession(
        game_id="g1",
        rules=Rules(level, rules),
        policy=RuleBasedPolicy(level, rules),
        events=events,
        config_hash="0123456789abcdef",
        nickname="ana",
        bot_style=bot_style,
        rng=random.Random(seed),
    )
    if state:
        session.state = replace(session.state, **state)
        session.sighting = None
    return session


def decision(move=None, predicted=None, version="rule-based", fallback=False) -> AppliedDecision:
    return AppliedDecision(move, predicted, version, fallback, None)


def response(move, predicted=None, version="model-9") -> DecisionResponse:
    return DecisionResponse(
        move=move,
        mode="chase",
        predicted_exit=predicted,
        exit_confidence=None,
        intercept_cell=None,
        model_version=version,
        memory={"x": 1},
    )


# --- game start ---------------------------------------------------------------------------


def test_game_start_event_and_valid_starts(toy_level, stream):
    session = make_session(toy_level, stream, bot_style="backtracker")
    (start,) = stream.events("game_start")
    assert start["source"] == "bot" and start["bot_style"] == "backtracker"
    assert start["player_nick"] == "ana"
    assert tuple(start["start_cell"]) in toy_level.start_cells
    assert start["minotaur_start"] == list(session.state.minotaur)
    assert session.state.minotaur not in toy_level.all_safe_cells
    assert isinstance(start["minotaur_seen"], bool)


def test_starts_vary_across_games(level, rules, stream):
    """FR-G-03, FR-G-17, FR-G-20 over 100 games on the committed level, under
    the Phase 2 rules (random exit, Minotaur anywhere)."""
    phase2 = replace(rules, active_exit="random", start_radius=None)
    exits, starts, minotaurs = set(), set(), set()
    for seed in range(100):
        s = make_session(level, stream, rules=phase2, seed=seed)
        exits.add(s.state.active_exit)
        starts.add(s.state.player)
        minotaurs.add(s.state.minotaur)
    assert exits == {0, 1, 2}
    assert len(starts) > 5 and len(minotaurs) > 30


def test_committed_rules_start_the_minotaur_around_the_middle(level, rules, stream):
    """Phase 4b: the furthest exit from the start cell, and the Minotaur within
    minotaur.start_radius of the middle and still min_start_distance away."""
    from mazecore import graph as g
    from mazecore.spawn import maze_centre

    centre = maze_centre(level.maze)
    exits, minotaurs = set(), set()
    for seed in range(100):
        s = make_session(level, stream, rules=rules, seed=seed)
        start, minotaur = s.state.player, s.state.minotaur
        assert s.state.active_exit == s.rules.furthest_exit(start)
        assert ((minotaur[0] - centre[0]) ** 2 + (minotaur[1] - centre[1]) ** 2) ** 0.5 <= rules.start_radius
        assert g.bfs_distances(level.maze.graph, start)[minotaur] >= rules.min_start_distance
        exits.add(s.state.active_exit)
        minotaurs.add(minotaur)
    assert exits == {0, 1, 2}  # Phase 4c: each exit is the furthest of four starts
    assert len(minotaurs) > 15


# --- the decision request (Appendix D, FR-G-04) ---------------------------------------------


def test_decision_request_carries_only_what_the_minotaur_may_know(toy_level, stream):
    session = make_session(toy_level, stream, player=(1, 3), minotaur=(5, 1), active_exit=1)
    body = session.decision_request()
    assert set(body) == {
        "game_id", "source", "bot_style", "config_hash", "tick", "minotaur",
        "idle_ticks", "sighting", "noise", "memory",
    }  # fmt: skip
    DecisionRequest.model_validate(body)  # strict schema, no extra field
    assert body["tick"] == 1 and body["minotaur"] == [5, 1]
    assert body["sighting"] is None and body["noise"] is None  # not in sight, not heard


def test_a_sighting_reports_the_players_cell_after_the_tick(toy_level, stream):
    session = make_session(toy_level, stream, player=(1, 3), minotaur=(5, 3), active_exit=1)
    session.apply(decision(Direction.LEFT), STILL)  # Minotaur to (4, 3), same row: in sight
    assert session.decision_request()["sighting"] == [1, 3]


def test_running_near_the_minotaur_is_heard(toy_level, stream):
    session = make_session(toy_level, stream, player=(1, 3), minotaur=(5, 1), active_exit=1)
    session.apply(decision(Direction.LEFT), PlayerInput(Direction.RIGHT, True))  # player to (3, 3)
    body = session.decision_request()
    assert body["noise"] == [3, 3]
    (step,) = stream.events("step")
    assert step["minotaur_heard"] is True and step["running"] is True


# --- endings ------------------------------------------------------------------------------


def test_escape(toy_level, stream):
    session = make_session(toy_level, stream, player=(7, 3), minotaur=(1, 3), active_exit=1)
    tick = session.apply(decision(Direction.RIGHT), PlayerInput(Direction.DOWN, True))
    assert tick.ended and session.result == "escaped"
    hidden = tick.state["minotaur"] is None  # out of sight on the last tick
    minotaur = [session.state.minotaur[0], session.state.minotaur[1]]
    assert session.end_message() == {
        "type": "end", "result": "escaped", "tick": 1, "duration_s": 0.1, "exit_used": 1, "catch_cell": None,
        "minotaur": minotaur,  # revealed once the game is over
    }  # fmt: skip
    assert hidden
    (end,) = stream.events("game_end")
    assert end["result"] == "escaped" and end["exit_used"] == 1 and end["catch_x"] is None
    assert len(stream.events("prediction_outcome")) == 10


def test_catch(toy_level, stream):
    session = make_session(toy_level, stream, player=(3, 3), minotaur=(4, 3), active_exit=1)
    tick = session.apply(decision(Direction.LEFT), STILL)
    assert tick.ended and session.result == "caught"
    assert session.end_message()["catch_cell"] == [3, 3]
    assert session.end_message()["minotaur"] is None  # only an escape reveals it
    (end,) = stream.events("game_end")
    assert (end["catch_x"], end["catch_y"], end["exit_used"]) == (3, 3, None)


def test_timeout_on_exactly_the_limit_tick(toy_level, stream):
    """FR-G-18: the player hides in a safe zone; the game ends on tick max_ticks."""
    rules = replace(TOY_RULES, max_duration_seconds=2.0)  # 20 ticks
    session = make_session(toy_level, stream, rules=rules, player=(1, 1), minotaur=(5, 3), active_exit=1)
    for _ in range(19):
        assert not session.apply(session.fallback(), STILL).ended
    assert session.apply(session.fallback(), STILL).ended
    assert (session.result, session.tick) == ("timeout", 20)
    (end,) = stream.events("game_end")
    assert end["result"] == "timeout" and end["duration_s"] == 2.0
    assert len(stream.events("step")) == 20


def test_a_catch_on_the_limit_tick_stands(toy_level, stream):
    rules = replace(TOY_RULES, max_duration_seconds=0.1)  # 1 tick
    session = make_session(toy_level, stream, rules=rules, player=(3, 3), minotaur=(4, 3), active_exit=1)
    session.apply(decision(Direction.LEFT), STILL)
    assert session.result == "caught"


def test_abandon_does_not_apply_the_tick(toy_level, stream):
    """FR-G-19: one game_end, steps == duration_s * tick_rate."""
    session = make_session(toy_level, stream, player=(1, 1), minotaur=(5, 3), active_exit=1)
    for _ in range(3):
        session.apply(session.fallback(), STILL)
    session.abandon()
    session.abandon()  # idempotent
    (end,) = stream.events("game_end")
    assert end["result"] == "abandoned" and end["duration_s"] == 0.3
    assert len(stream.events("step")) == 3
    assert len(stream.events("prediction_outcome")) == 10


def test_abandoned_before_tick_one(toy_level, stream):
    session = make_session(toy_level, stream)
    session.abandon()
    (end,) = stream.events("game_end")
    assert end["duration_s"] == 0
    assert stream.events("prediction_outcome") == []


# --- decisions and the fallback (FR-M-22) --------------------------------------------------


def test_a_valid_service_decision_is_used(toy_level, stream):
    session = make_session(toy_level, stream, player=(1, 1), minotaur=(3, 3), active_exit=1)
    used = session.resolve(DecisionOutcome(response("right", predicted=1), None, 3.0))
    assert used == AppliedDecision(Direction.RIGHT, 1, "model-9", False, {"x": 1})
    assert stream.events("fallback") == []


@pytest.mark.parametrize("failure", ["deadline", "error", "config_mismatch"])
def test_a_failed_request_falls_back(toy_level, stream, failure):
    session = make_session(toy_level, stream, player=(1, 1), minotaur=(3, 3), active_exit=1)
    used = session.resolve(DecisionOutcome(None, failure, 50.0))
    assert used.from_fallback and used.model_version == "rule-based"
    (event,) = stream.events("fallback")
    assert event["reason"] == failure and event["latency_ms"] == 50.0
    assert event["game_id"] == "g1"


def test_an_illegal_move_falls_back(toy_level, stream):
    session = make_session(toy_level, stream, player=(1, 1), minotaur=(2, 3), active_exit=1)
    used = session.resolve(DecisionOutcome(response("up"), None, 3.0))  # (2, 2) is a wall
    assert used.from_fallback
    assert stream.events("fallback")[0]["reason"] == "illegal_move"


def test_standing_still_past_the_limit_is_illegal(toy_level, stream):
    session = make_session(
        toy_level, stream, player=(1, 1), minotaur=(3, 3), active_exit=1,
        minotaur_idle_ticks=TOY_RULES.max_idle_ticks,
    )  # fmt: skip
    used = session.resolve(DecisionOutcome(response(None), None, 3.0))
    assert used.from_fallback and used.move is not None
    assert stream.events("fallback")[0]["reason"] == "illegal_move"


def test_an_unknown_exit_prediction_is_an_error(toy_level, stream):
    session = make_session(toy_level, stream, player=(1, 1), minotaur=(3, 3), active_exit=1)
    session.resolve(DecisionOutcome(response("right", predicted=7), None, 3.0))
    assert stream.events("fallback")[0]["reason"] == "error"


def test_last_resort_when_the_fallback_fails(toy_level, stream):
    session = make_session(toy_level, stream, player=(1, 1), minotaur=(3, 1), active_exit=1)

    class Broken:
        def decide(self, obs):
            raise RuntimeError("policy bug")

    session.policy = Broken()
    used = session.fallback()
    assert used.move == Direction.RIGHT  # up is a wall; right (4, 1) is the first legal cell
    assert used.predicted_exit is None and used.from_fallback
    assert "last resort" in stream.events("error")[0]["message"]


# --- Minotaur speed (SRS 4.2) -------------------------------------------------------------


@pytest.mark.parametrize(("hundredths", "moves_in_100"), [(100, 100), (80, 80), (50, 50), (35, 35)])
def test_move_schedule(hundredths, moves_in_100):
    schedule = MoveSchedule(hundredths)
    pattern = [schedule.next_tick() for _ in range(100)]
    assert pattern[0] is True  # tick 1 is always a move tick
    assert sum(pattern) == moves_in_100


def test_speed_08_moves_on_four_of_every_five_ticks():
    schedule = MoveSchedule(80)
    pattern = [schedule.next_tick() for _ in range(50)]
    assert all(sum(pattern[i : i + 5]) == 4 for i in range(len(pattern) - 4))


def test_the_player_moves_only_on_its_move_ticks(toy_level, stream):
    """FR-G-06 with player.speed 0.5: the player moves on ticks 1, 3, 5 ..."""
    rules = replace(TOY_RULES, player_speed=0.5)
    session = make_session(toy_level, stream, rules=rules, player=(3, 3), minotaur=(5, 1), active_exit=1)
    right = PlayerInput(Direction.RIGHT, False)
    cells = []
    for _ in range(4):
        expected = session.player_moves_next()
        before = session.state.player
        session.apply(session.fallback(), right)
        assert (session.state.player != before) == expected
        cells.append(session.state.player)
    assert cells == [(4, 3), (4, 3), (5, 3), (5, 3)]
    steps = stream.events("step")
    assert [s["move"] for s in steps] == ["right", None, "right", None]  # nothing applied on off ticks


def test_running_on_a_move_tick_covers_run_speed_cells(toy_level, stream):
    rules = replace(TOY_RULES, player_speed=0.5)
    session = make_session(toy_level, stream, rules=rules, player=(1, 3), minotaur=(5, 1), active_exit=1)
    session.apply(session.fallback(), PlayerInput(Direction.RIGHT, True))
    assert session.state.player == (3, 3)


def test_no_move_on_other_ticks_and_idle_counts(toy_level, stream):
    rules = replace(TOY_RULES, speed=0.5)
    session = make_session(toy_level, stream, rules=rules, player=(1, 1), minotaur=(3, 3), active_exit=1)
    session.apply(decision(Direction.RIGHT), STILL)  # tick 1: a move tick
    assert session.state.minotaur == (4, 3)
    session.apply(decision(Direction.RIGHT), STILL)  # tick 2: not a move tick
    assert session.state.minotaur == (4, 3) and session.state.minotaur_idle_ticks == 1


# --- prediction_outcome cadence (Appendix B) ------------------------------------------------


def test_prediction_outcome_checkpoints_and_attribution(toy_level, stream):
    session = make_session(toy_level, stream, player=(1, 1), minotaur=(3, 3), active_exit=1)
    plan = [(0, "model-9", False), (1, "model-9", False), (None, "rule-based", True), (2, "model-9", False)]
    for predicted, version, fallback in plan:
        move = session.fallback().move
        session.apply(decision(move, predicted, version, fallback), STILL)
    session.abandon()
    outcomes = stream.events("prediction_outcome")
    assert [o["game_time_pct"] for o in outcomes] == list(range(10, 101, 10))
    # T = 4: checkpoint ticks 1,1,2,2,2,3,3,4,4,4
    assert [o["predicted_exit"] for o in outcomes] == [0, 0, 1, 1, 1, None, None, 2, 2, 2]
    assert [o["correct"] for o in outcomes] == [False, False, True, True, True] + [False] * 5
    assert [o["from_fallback"] for o in outcomes] == [False] * 5 + [True, True] + [False] * 3
    assert outcomes[5]["model_version"] == "rule-based" and outcomes[0]["model_version"] == "model-9"
    assert all(o["actual_exit"] == 1 for o in outcomes)


# --- what the client is sent (Appendix E) ---------------------------------------------------


def test_messages_never_reveal_hidden_state(toy_level, stream):
    session = make_session(toy_level, stream, player=(1, 3), minotaur=(5, 1), active_exit=1)
    welcome = session.welcome("5", "rule-based")
    assert set(welcome) == {
        "type", "game_id", "build", "model_version", "tick_rate", "max_ticks", "maze", "exits",
        "active_exit", "safe_zones", "player", "minotaur",
    }  # fmt: skip
    assert welcome["minotaur"] is None  # out of sight
    state = session.apply(decision(Direction.RIGHT), STILL).state
    assert set(state) == {"type", "tick", "elapsed_s", "player", "running", "minotaur"}
    assert state["minotaur"] is None
    (step,) = stream.events("step")
    assert step["minotaur_seen"] is False
    assert [step["minotaur_x"], step["minotaur_y"]] == [6, 1]  # logged, never sent


def test_step_event_fields(toy_level, stream):
    session = make_session(toy_level, stream, player=(3, 3), minotaur=(5, 1), active_exit=1)
    session.apply(decision(Direction.RIGHT), PlayerInput(Direction.DOWN, False))
    (step,) = stream.events("step")
    assert step["tick"] == 1 and (step["x"], step["y"]) == (3, 4)
    assert step["move"] == "down" and step["running"] is False
    assert step["dist_to_exits"] == [
        toy_level.maze.exit_distances[0][(3, 4)],
        toy_level.maze.exit_distances[1][(3, 4)],
    ]
