"""Feature extraction: one implementation, imported by training (``model/``)
and serving (``minotaur/``) alike (FR-M-23). See ``features.schema``."""

from __future__ import annotations

import math
from collections.abc import Sequence

from mazecore.maze import Cell, Level
from mazecore.settings import RuleSettings
from mazecore.track import Sighting, Track

from features.schema import EXIT_COUNT, FEATURE_NAMES, SHORT_WINDOW

NAN = math.nan


class FeatureExtractor:
    """Feature rows for one level under one set of rule settings."""

    def __init__(self, level: Level, rules: RuleSettings) -> None:
        exits = sorted(level.maze.exits, key=lambda e: e.id)
        if [e.id for e in exits] != list(range(EXIT_COUNT)):
            raise ValueError(
                f"the feature schema needs exits 0..{EXIT_COUNT - 1}, got {[e.id for e in exits]}"
            )
        self._distances = [level.maze.exit_distances[e.id] for e in exits]
        self.memory_ticks = rules.memory_ticks

    def distances(self, cell: Cell) -> list[float]:
        return [float(d[cell]) if cell in d else NAN for d in self._distances]

    def nearest_exit(self, cell: Cell) -> int | None:
        """The nearest-exit baseline (FR-M-18, Appendix D), ties to the lowest id."""
        options = [(d[cell], i) for i, d in enumerate(self._distances) if cell in d]
        return min(options)[1] if options else None

    def extract(self, track: Track, tick: int, minotaur: Cell) -> list[float]:
        """The feature row for the decision for ``tick``, given the track that
        decision knows (observations up to the end of ``tick - 1``) and the
        Minotaur's cell when it decides."""
        if tick < 1:
            raise ValueError(f"decision ticks start at 1, got {tick}")
        row = dict.fromkeys(FEATURE_NAMES, NAN)
        row["ticks_elapsed"] = float(tick - 1)
        row["has_obs"] = 1.0 if track else 0.0
        row["obs_count"] = float(len(track))
        if track:
            self._observed(row, track, tick)
        row["minotaur_x"], row["minotaur_y"] = float(minotaur[0]), float(minotaur[1])
        for i, distance in enumerate(self.distances(minotaur)):
            row[f"minotaur_dist_exit_{i}"] = distance
        return [row[name] for name in FEATURE_NAMES]

    def _observed(self, row: dict[str, float], track: Sequence[Sighting], tick: int) -> None:
        last, first = track[-1], track[0]
        since = (tick - 1) - last.tick
        row["last_x"], row["last_y"] = float(last.cell[0]), float(last.cell[1])
        row["ticks_since_obs"] = float(since)
        row["obs_recent"] = 1.0 if since < self.memory_ticks else 0.0
        row["last_heard"] = 1.0 if last.heard else 0.0
        row["heard_share"] = sum(s.heard for s in track) / len(track)
        here = self.distances(last.cell)
        recent = next(s for s in track if s.tick >= last.tick - SHORT_WINDOW)
        short = self.distances(recent.cell) if recent is not last else None
        whole = self.distances(first.cell) if first is not last else None
        for i in range(EXIT_COUNT):
            row[f"dist_exit_{i}"] = here[i]
            row[f"d8_exit_{i}"] = NAN if short is None else here[i] - short[i]
            row[f"dtrack_exit_{i}"] = NAN if whole is None else here[i] - whole[i]
        row["track_span"] = float(last.tick - first.tick)
        row["first_x"], row["first_y"] = float(first.cell[0]), float(first.cell[1])
        nearest = self.nearest_exit(last.cell)
        row["nearest_exit"] = NAN if nearest is None else float(nearest)
