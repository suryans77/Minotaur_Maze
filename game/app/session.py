"""One game from start to end: the authoritative session engine (SRS 3, 4.2,
Appendices B, D and E).

Pure game logic with no network I/O, driven tick by tick by the WebSocket
loop (``app.runtime``), so every rule here is testable without sockets:

* game start: active exit, player start (FR-G-17) and Minotaur start
  (FR-G-20), and the ``game_start`` event;
* the decision request for each tick, built only from what the Minotaur
  may know (Appendix D);
* checking every decision before it is used, and the FR-M-22 fallback to
  the same rule-based policy, then the Appendix D last resort;
* applying the tick with the Minotaur's speed schedule, the ``step`` event,
  and the four endings: escaped, caught, timeout (FR-G-18) and abandoned
  (FR-G-19);
* ``game_end`` and the ten ``prediction_outcome`` events (Appendix B).

The client only ever receives what ``welcome``, ``state_message`` and
``end_message`` build: never the Minotaur's position out of sight while the
game is running (``end`` reveals it after an escape), its mode, memory or
predictions (Appendix E).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any

from mazecore.decision_api import DecisionResponse
from mazecore.eventlog import EventLog
from mazecore.maze import Cell
from mazecore.movement import Direction, IllegalMove, PlayerInput, minotaur_destination
from mazecore.perception import line_of_sight
from mazecore.policy import MODEL_VERSION, Observation, RuleBasedPolicy, last_resort_move
from mazecore.spawn import choose_minotaur_start

from app.rules import GameState, MoveSchedule, Outcome, Rules

ESCAPED, CAUGHT, TIMEOUT, ABANDONED = "escaped", "caught", "timeout", "abandoned"
DEADLINE, ERROR, ILLEGAL_MOVE, CONFIG_MISMATCH = "deadline", "error", "illegal_move", "config_mismatch"
CHECKPOINTS = tuple(range(10, 101, 10))  # prediction_outcome game_time_pct


def cell_list(cell: Cell | None) -> list[int] | None:
    return None if cell is None else [cell[0], cell[1]]


@dataclass(frozen=True)
class DecisionOutcome:
    """What came back from the minotaur service for one decision: a valid
    response, or the reason there is none (``deadline``, ``error`` or
    ``config_mismatch``), and how long the game server waited."""

    response: DecisionResponse | None
    failure: str | None
    latency_ms: float


@dataclass(frozen=True)
class AppliedDecision:
    """The decision the game used for one tick."""

    move: Direction | None
    predicted_exit: int | None
    model_version: str
    from_fallback: bool
    memory: dict[str, Any] | None


class NoLegalMove(RuntimeError):
    """The last resort found no legal Minotaur move (impossible on a validated level)."""


@dataclass
class TickResult:
    state: dict[str, Any]
    ended: bool


@dataclass
class GameSession:
    game_id: str
    rules: Rules
    policy: RuleBasedPolicy
    events: EventLog
    config_hash: str
    nickname: str
    bot_style: str | None
    rng: random.Random
    state: GameState = field(init=False)
    result: str | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        level, settings = self.rules.level, self.rules.settings
        active_exit, start = self.rules.choose_exit_and_start(self.rng)
        minotaur = choose_minotaur_start(
            level, start, settings.min_start_distance, self.rng, self.policy.region, settings.start_radius
        )
        self.state = GameState(
            tick=0, player=start, minotaur=minotaur, active_exit=active_exit, start_cell=start
        )
        self.schedule = MoveSchedule(settings.speed_hundredths)
        # The player's speed is scheduled the same way (FR-G-06, player.speed).
        self.player_schedule = MoveSchedule(settings.player_speed_hundredths)
        self.max_ticks = settings.max_ticks
        # What the Minotaur will know when it decides tick 1 (Appendix D).
        seen = line_of_sight(level.maze, minotaur, start, settings.sight_range)
        self.sighting: Cell | None = start if seen else None
        self.noise: Cell | None = None
        self.memory: dict[str, Any] | None = None
        self.decisions: list[AppliedDecision] = []
        self.running = False
        self.emit(
            "game_start",
            active_exit=active_exit,
            start_cell=cell_list(start),
            player_nick=self.nickname,
            minotaur_start=cell_list(minotaur),
            minotaur_seen=seen,
        )

    # --- identity and events ---------------------------------------------------------

    @property
    def source(self) -> str:
        return "human" if self.bot_style is None else "bot"

    @property
    def tick(self) -> int:
        """Ticks applied so far (T in Appendix B)."""
        return self.state.tick

    def emit(self, event: str, **fields: Any) -> dict[str, Any]:
        return self.events.emit(
            event, game_id=self.game_id, source=self.source, bot_style=self.bot_style, **fields
        )

    def error(self, message: str, exc: BaseException | None = None) -> None:
        self.events.error(message, exc, game_id=self.game_id, source=self.source, bot_style=self.bot_style)

    # --- the Minotaur's decision ---------------------------------------------------------

    def decision_request(self) -> dict[str, Any]:
        """The Appendix D request for the next tick: nothing the Minotaur may not know."""
        return {
            "game_id": self.game_id,
            "source": self.source,
            "bot_style": self.bot_style,
            "config_hash": self.config_hash,
            "tick": self.tick + 1,
            "minotaur": cell_list(self.state.minotaur),
            "idle_ticks": self.state.minotaur_idle_ticks,
            "sighting": cell_list(self.sighting),
            "noise": cell_list(self.noise),
            "memory": self.memory,
        }

    def _check(self, move: Direction | None) -> None:
        settings = self.rules.settings
        minotaur_destination(
            self.rules.level,
            self.state.minotaur,
            move,
            self.state.minotaur_idle_ticks,
            settings.max_idle_ticks,
        )

    def resolve(self, outcome: DecisionOutcome) -> AppliedDecision:
        """The decision to use for the next tick: the service's if it is valid
        and legal, otherwise the fallback's (FR-M-22), logged as ``fallback``."""
        reason = outcome.failure
        response = outcome.response
        if response is not None:
            move = None if response.move is None else Direction.parse(response.move)
            exits = {e.id for e in self.rules.level.maze.exits}
            if response.predicted_exit is not None and response.predicted_exit not in exits:
                reason = ERROR
            else:
                try:
                    self._check(move)
                except IllegalMove:
                    reason = ILLEGAL_MOVE
                else:
                    return AppliedDecision(
                        move, response.predicted_exit, response.model_version, False, response.memory
                    )
        self.emit("fallback", reason=reason or ERROR, latency_ms=round(outcome.latency_ms, 2))
        return self.fallback()

    def fallback(self) -> AppliedDecision:
        """The rule-based policy, run locally; then the Appendix D last resort."""
        try:
            decision = self.policy.decide(
                Observation(
                    tick=self.tick + 1,
                    minotaur=self.state.minotaur,
                    idle_ticks=self.state.minotaur_idle_ticks,
                    sighting=self.sighting,
                    noise=self.noise,
                    memory=self.memory,
                )
            )
            self._check(decision.move)
            return AppliedDecision(
                decision.move, decision.predicted_exit, MODEL_VERSION, True, decision.memory
            )
        except Exception as exc:  # the fallback must never stop the game
            self.error("rule-based fallback failed; using the last resort", exc)
        move = last_resort_move(self.rules.level, self.state.minotaur)
        if move is None:
            raise NoLegalMove(f"no legal Minotaur move from {list(self.state.minotaur)}")
        return AppliedDecision(move, None, MODEL_VERSION, True, self.memory)

    # --- one tick ------------------------------------------------------------------------

    def player_moves_next(self) -> bool:
        """Whether the next tick is one of the player's move ticks. The runtime
        only consumes a tap on such a tick, so a short key press is never lost."""
        return self.player_schedule.peek()

    def apply(self, decision: AppliedDecision, player_input: PlayerInput) -> TickResult:
        """Apply the next tick and return the ``state`` message for the client.
        On a tick that is not one of the player's move ticks the player stays
        put, whatever keys are held."""
        if self.result is not None:
            raise RuntimeError(f"the game has ended: {self.result}")
        if not self.player_schedule.next_tick():
            player_input = PlayerInput(None, player_input.running)
        moves = self.schedule.next_tick()
        state, report = self.rules.step(self.state, player_input, decision.move, minotaur_moves=moves)
        self.state = state
        self.decisions.append(decision)
        self.memory = decision.memory
        self.sighting = state.player if report.in_sight else None
        self.noise = report.noise_at if report.minotaur_heard else None
        self.running = player_input.running and bool(report.player_path)
        maze = self.rules.level.maze
        self.emit(
            "step",
            tick=state.tick,
            x=state.player[0],
            y=state.player[1],
            move=None if player_input.direction is None else player_input.direction.name.lower(),
            dist_to_exits=[maze.exit_distances[e.id].get(state.player) for e in sorted(maze.exits, key=_id)],
            running=self.running,
            minotaur_seen=report.in_sight,
            minotaur_x=state.minotaur[0],
            minotaur_y=state.minotaur[1],
            minotaur_heard=report.minotaur_heard,
        )
        message = self.state_message(report.in_sight)
        if state.outcome is Outcome.ESCAPED:
            self.finish(ESCAPED)
        elif state.outcome is Outcome.CAUGHT:
            self.finish(CAUGHT)
        elif state.tick >= self.max_ticks:
            self.finish(TIMEOUT)
        return TickResult(message, self.result is not None)

    # --- the end -------------------------------------------------------------------------

    def abandon(self) -> None:
        """FR-G-19: end the game at a tick boundary without applying that tick."""
        if self.result is None:
            self.finish(ABANDONED)

    def finish(self, result: str) -> None:
        self.result = result
        state = self.state
        catch = state.catch_cell if result == CAUGHT else None
        self.emit(
            "game_end",
            result=result,
            duration_s=self.duration_s,
            exit_used=state.active_exit if result == ESCAPED else None,
            catch_x=None if catch is None else catch[0],
            catch_y=None if catch is None else catch[1],
        )
        self.emit_prediction_outcomes()

    @property
    def duration_s(self) -> float:
        return round(self.tick / self.rules.settings.tick_rate, 3)

    def emit_prediction_outcomes(self) -> None:
        """Appendix B cadence: ten events at 10 %, 20 % ... 100 % of game time,
        each for the decision used at tick ceil(p * T / 100)."""
        total = len(self.decisions)
        if total < 1:
            return
        for pct in CHECKPOINTS:
            decision = self.decisions[math.ceil(pct * total / 100) - 1]
            predicted = decision.predicted_exit
            self.events.emit(
                "prediction_outcome",
                game_id=self.game_id,
                source=self.source,
                bot_style=self.bot_style,
                decision_model_version=decision.model_version,
                predicted_exit=predicted,
                actual_exit=self.state.active_exit,
                correct=predicted is not None and predicted == self.state.active_exit,
                game_time_pct=pct,
                from_fallback=decision.from_fallback,
            )

    # --- messages to the client (Appendix E) -------------------------------------------

    def visible_minotaur(self, in_sight: bool) -> list[int] | None:
        return cell_list(self.state.minotaur) if in_sight else None

    def welcome(self, build: str, model_version: str) -> dict[str, Any]:
        level, settings = self.rules.level, self.rules.settings
        maze = level.maze
        return {
            "type": "welcome",
            "game_id": self.game_id,
            "build": build,
            "model_version": model_version,
            "tick_rate": settings.tick_rate,
            "max_ticks": self.max_ticks,
            "maze": {"width": maze.width, "height": maze.height, "grid": list(maze.grid)},
            "exits": [{"id": e.id, "cell": cell_list(e.cell)} for e in sorted(maze.exits, key=_id)],
            "active_exit": self.state.active_exit,
            "safe_zones": [
                sorted((cell_list(c) for c in level.safe_zones[e.id]), key=lambda c: (c[1], c[0]))
                for e in sorted(maze.exits, key=_id)
            ],
            "player": cell_list(self.state.player),
            "minotaur": self.visible_minotaur(self.sighting is not None),
        }

    def state_message(self, in_sight: bool) -> dict[str, Any]:
        return {
            "type": "state",
            "tick": self.tick,
            "elapsed_s": self.duration_s,
            "player": cell_list(self.state.player),
            "running": self.running,
            "minotaur": self.visible_minotaur(in_sight),
        }

    def end_message(self) -> dict[str, Any]:
        state = self.state
        return {
            "type": "end",
            "result": self.result,
            "tick": self.tick,
            "duration_s": self.duration_s,
            "exit_used": state.active_exit if self.result == ESCAPED else None,
            "catch_cell": cell_list(state.catch_cell) if self.result == CAUGHT else None,
            # Shown once the player has escaped: the game is over, so it changes nothing.
            "minotaur": cell_list(state.minotaur) if self.result == ESCAPED else None,
        }


def _id(exit_: Any) -> int:
    return exit_.id
