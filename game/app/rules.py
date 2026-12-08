"""One game's rules, tick by tick (FR-G-03 to FR-G-09, FR-G-11, FR-G-17).

Offline and deterministic: no clock, no network, no AI. The game loop
(Phase 2) calls ``Rules.step`` once per tick with the player's input and the
Minotaur's chosen move; the Minotaur's decision itself comes from the
minotaur service.

Order within a tick:

1. The Minotaur's move is checked (``IllegalMove`` if it breaks a rule).
   Nothing changes if it is illegal.
2. The player moves, one cell at a time along their path. Entering the
   Minotaur's cell is a catch; entering the active exit is a win. Either ends
   the game at that cell, and the Minotaur does not move.
3. Otherwise the Minotaur moves. Landing on the player's cell is a catch.
   A swap, where the two pass each other, is already a catch in step 2,
   because the player entered the Minotaur's cell.
4. Perception at the end of the tick: whether the player made noise (ran
   and actually moved), whether the Minotaur heard it, and whether the two
   see each other.

Other exits are ordinary walkable cells for the player. The Minotaur can
never enter a safe zone, so a player inside one cannot be caught.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from enum import Enum

from mazecore.maze import Cell, Level
from mazecore.movement import (
    WALK_SPEED,
    Direction,
    IllegalMove,
    PlayerInput,
    minotaur_destination,
    player_path,
)
from mazecore.perception import hears, line_of_sight
from mazecore.settings import FURTHEST_EXIT, RuleSettings


class GameOver(RuntimeError):
    """``step`` was called on a game that has already ended."""


class Outcome(Enum):
    ONGOING = "ongoing"
    ESCAPED = "escaped"  # Appendix B game_end.result
    CAUGHT = "caught"


@dataclass(frozen=True)
class GameState:
    tick: int
    player: Cell
    minotaur: Cell
    active_exit: int  # exit id; known to the player, never sent to the Minotaur (FR-G-04)
    start_cell: Cell
    minotaur_idle_ticks: int = 0
    outcome: Outcome = Outcome.ONGOING
    catch_cell: Cell | None = None


@dataclass(frozen=True)
class TickReport:
    player_path: tuple[Cell, ...]  # cells the player entered this tick, in order
    noise_at: Cell | None  # where the player made noise, if they ran
    minotaur_heard: bool
    in_sight: bool  # the Minotaur and the player see each other
    outcome: Outcome


class MoveSchedule:
    """Which ticks are move ticks, for the Minotaur (SRS 4.2, "Minotaur speed")
    and, the same way, for the player (FR-G-06, ``player.speed``).

    A move credit counted exactly in hundredths starts at ``1 - speed``.
    Before each tick it gains ``speed``; if it is then at least 1 the tick is
    a move tick and the credit drops by 1. Tick 1 is therefore always a move
    tick, speed 1.0 moves every tick and speed 0.8 on 4 ticks in every 5.
    """

    SCALE = 100

    def __init__(self, speed_hundredths: int) -> None:
        if not 1 <= speed_hundredths <= self.SCALE:
            raise ValueError(f"speed must be 0.01 to 1.00, got {speed_hundredths}/100")
        self.speed = speed_hundredths
        self.credit = self.SCALE - speed_hundredths

    def peek(self) -> bool:
        """Whether the next tick is a move tick, without advancing."""
        return self.credit + self.speed >= self.SCALE

    def next_tick(self) -> bool:
        """Advance by one tick; True if the Minotaur moves on it."""
        self.credit += self.speed
        if self.credit >= self.SCALE:
            self.credit -= self.SCALE
            return True
        return False


class Rules:
    """The rules of one level under one set of settings."""

    def __init__(self, level: Level, settings: RuleSettings) -> None:
        self.level = level
        self.settings = settings
        self.maze = level.maze
        self._exit_cells = {e.id: e.cell for e in self.maze.exits}

    # --- game start -------------------------------------------------------------

    def choose_active_exit(self, rng: random.Random) -> int:
        """FR-G-03: one of the exits, uniformly at random."""
        return rng.choice(sorted(self._exit_cells))

    def furthest_exit(self, start: Cell) -> int:
        """The exit furthest from ``start`` by shortest walkable path, ties to the lowest id."""
        distances = self.maze.exit_distances
        reachable = [(distances[i][start], -i) for i in sorted(self._exit_cells) if start in distances[i]]
        if not reachable:
            raise ValueError(f"no exit is reachable from {list(start)}")
        return -max(reachable)[1]

    def choose_exit_and_start(self, rng: random.Random) -> tuple[int, Cell]:
        """The active exit and the player's start cell for a new game.

        ``game.active_exit: random``: the exit, then the start cell, each
        uniformly at random (in that order, so a seed gives the same game as
        before the setting existed). ``furthest``: a random start cell, then
        the exit furthest from it (``furthest_exit``)."""
        if self.settings.active_exit == FURTHEST_EXIT:
            start = self.choose_start_cell(rng)
            return self.furthest_exit(start), start
        active_exit = self.choose_active_exit(rng)
        return active_exit, self.choose_start_cell(rng)

    def choose_start_cell(self, rng: random.Random) -> Cell:
        """FR-G-17: one of the level's start cells, uniformly at random."""
        if not self.level.start_cells:
            raise ValueError("the level has no start cells")
        return rng.choice(self.level.start_cells)

    def new_game(self, rng: random.Random, minotaur_start: Cell) -> GameState:
        """A new game with an active exit and start cell (``choose_exit_and_start``).
        Where the Minotaur starts is the caller's choice; it must be a cell
        the Minotaur may stand on, away from the player."""
        active_exit, start = self.choose_exit_and_start(rng)
        if not self.maze.is_walkable(minotaur_start) or minotaur_start in self.level.all_safe_cells:
            raise ValueError(f"the Minotaur cannot start at {list(minotaur_start)}")
        if minotaur_start == start:
            raise ValueError("the Minotaur cannot start on the player's cell")
        return GameState(
            tick=0, player=start, minotaur=minotaur_start, active_exit=active_exit, start_cell=start
        )

    # --- one tick -----------------------------------------------------------------

    def speed(self, running: bool) -> int:
        return self.settings.run_speed if running else WALK_SPEED

    def step(
        self,
        state: GameState,
        player_input: PlayerInput,
        minotaur_move: Direction | None,
        *,
        minotaur_moves: bool = True,
    ) -> tuple[GameState, TickReport]:
        """Apply one tick. ``minotaur_moves`` is whether this is one of the
        Minotaur's move ticks (``MoveSchedule``); on other ticks its move is
        not applied and it stays where it is (SRS 4.2, "Minotaur speed")."""
        if state.outcome is not Outcome.ONGOING:
            raise GameOver(f"the game has ended: {state.outcome.value}")

        if minotaur_moves:
            minotaur_to = minotaur_destination(
                self.level,
                state.minotaur,
                minotaur_move,
                state.minotaur_idle_ticks,
                self.settings.max_idle_ticks,
            )
        else:
            minotaur_to = state.minotaur

        target_exit = self._exit_cells[state.active_exit]
        planned = player_path(
            self.maze, state.player, player_input.direction, self.speed(player_input.running)
        )
        entered: list[Cell] = []
        outcome, catch_cell = Outcome.ONGOING, None
        for cell in planned:
            entered.append(cell)
            if cell == state.minotaur:
                outcome, catch_cell = Outcome.CAUGHT, cell
                break
            if cell == target_exit:
                outcome = Outcome.ESCAPED
                break
        player = entered[-1] if entered else state.player

        minotaur, idle = state.minotaur, state.minotaur_idle_ticks
        if outcome is Outcome.ONGOING:
            idle = idle + 1 if minotaur_to == state.minotaur else 0
            minotaur = minotaur_to
            if minotaur == player:
                outcome, catch_cell = Outcome.CAUGHT, player

        noise_at = player if player_input.running and entered else None
        report = TickReport(
            player_path=tuple(entered),
            noise_at=noise_at,
            minotaur_heard=noise_at is not None
            and hears(
                self.maze, noise_at, minotaur, self.settings.hearing_radius, self.settings.through_walls
            ),
            in_sight=line_of_sight(self.maze, minotaur, player, self.settings.sight_range),
            outcome=outcome,
        )
        new_state = replace(
            state,
            tick=state.tick + 1,
            player=player,
            minotaur=minotaur,
            minotaur_idle_ticks=idle,
            outcome=outcome,
            catch_cell=catch_cell,
        )
        return new_state, report


__all__ = ["GameOver", "GameState", "IllegalMove", "Outcome", "Rules", "TickReport"]
