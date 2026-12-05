"""Where the Minotaur starts (FR-G-20).

Eligible Minotaur start cells, for a given player start cell, are the cells
the Minotaur may stand on (walkable, outside every safe zone) that have at
least one neighbour it may enter, so it always has a legal move (SRS
Appendix D, "Last resort"), and that are at least ``min_start_distance``
moves from the player's start by shortest walkable path.

Level validation fails if any player start cell has no eligible Minotaur
start (``validate_minotaur_starts``).
"""

from __future__ import annotations

import random

from mazecore import graph as g
from mazecore.maze import Cell, Level, Violation


def minotaur_region(level: Level) -> dict[Cell, list[Cell]]:
    """The cells the Minotaur may stand on, each with the neighbours it may enter."""
    return level.minotaur_graph()


def eligible_minotaur_starts(
    level: Level, player_start: Cell, min_distance: int, region: dict[Cell, list[Cell]] | None = None
) -> tuple[Cell, ...]:
    """Every eligible Minotaur start cell for this player start, sorted by (y, x)."""
    region = minotaur_region(level) if region is None else region
    distance = g.bfs_distances(level.maze.graph, player_start)
    cells = [c for c, nbrs in region.items() if nbrs and distance.get(c, -1) >= min_distance]
    return tuple(sorted(cells, key=lambda c: (c[1], c[0])))


def choose_minotaur_start(
    level: Level,
    player_start: Cell,
    min_distance: int,
    rng: random.Random,
    region: dict[Cell, list[Cell]] | None = None,
) -> Cell:
    """FR-G-20: one of the eligible cells, uniformly at random."""
    cells = eligible_minotaur_starts(level, player_start, min_distance, region)
    if not cells:
        raise ValueError(f"no eligible Minotaur start for player start {list(player_start)}")
    return rng.choice(cells)


def validate_minotaur_starts(level: Level, min_distance: int) -> list[Violation]:
    """FR-G-20: every player start cell needs at least one eligible Minotaur start."""
    region = minotaur_region(level)
    return [
        Violation(
            "FR-G-20",
            f"start cell {list(start)} has no Minotaur start cell at least {min_distance} moves away",
        )
        for start in level.start_cells
        if not eligible_minotaur_starts(level, start, min_distance, region)
    ]
