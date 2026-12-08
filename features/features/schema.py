"""The exit predictor's feature schema, version 1 (SRS 4.1, FR-M-23).

One row per Minotaur decision. Every feature is computed from the Minotaur's
observation track (``mazecore.track``) and the decision's tick, so it uses
only what the Minotaur knows when it decides (SRS 3.1, 4.6 "No leakage"):

* the maze and the three exit cells, which both sides know;
* the player's cell at the moments the Minotaur saw them or heard them run,
  and when that was;
* the Minotaur's own cell when it decides (it always knows where it is; the
  offline replay rebuilds it from ``minotaur_start``, ``minotaur_x`` and
  ``minotaur_y``, Appendix B "Offline scoring" step 1);
* the game time (the decision's tick).

Never an input: the active exit, the player's position on ticks the Minotaur
did not observe, ``step.dist_to_exits`` (computed from the true position),
the bot style or ``source`` (logging-only request fields, Appendix D).

A feature that cannot be computed yet (nothing observed, or only one
observation for a change) is ``NaN``, which LightGBM treats as missing. It is
never filled with a guess.

=====================  ==========================================================
Feature                Meaning, and why the Minotaur knows it
=====================  ==========================================================
ticks_elapsed          decision tick − 1: game time so far; the Minotaur counts ticks
has_obs                1 if the track holds any observation, else 0
obs_count              observations in the track (at most ``TRACK_LENGTH``)
last_x, last_y         the player's last observed cell
ticks_since_obs        ticks since that observation
obs_recent             1 if that observation is still recent (``memory_seconds``,
                       FR-M-03), else 0
last_heard             1 if the last observation was the player heard running
heard_share            share of the track's observations that were runs heard
dist_exit_{0,1,2}      shortest walkable path from the last observed cell to each
                       exit; the maze is public
d8_exit_{0,1,2}        change in that distance from the oldest observation within
                       ``SHORT_WINDOW`` ticks of the last one to the last one
                       ("change in distance to each exit over the last 8 ticks",
                       SRS 4.1); NaN with a single observation in the window
dtrack_exit_{0,1,2}    the same change from the oldest observation in the track
track_span             ticks between the oldest and the last observation in the track
first_x, first_y       the oldest observed cell in the track
nearest_exit           the nearest-exit baseline's answer (FR-M-18) from the last
                       observed cell, ties to the lowest id
minotaur_x, minotaur_y the Minotaur's own cell
minotaur_dist_exit_    shortest walkable path from the Minotaur's cell to each
{0,1,2}                exit. With nothing observed, where the Minotaur has been
                       without hearing or seeing the player is itself evidence
=====================  ==========================================================

The order of ``FEATURE_NAMES`` is the column order in training and serving.
``schema_fingerprint`` identifies the schema; a trained model records it in
its metadata and the serving side refuses a model whose fingerprint differs.
"""

from __future__ import annotations

import hashlib
import json

from mazecore.track import TRACK_LENGTH

SCHEMA_VERSION = 1
EXIT_COUNT = 3  # FR-G-03
SHORT_WINDOW = 8  # ticks (SRS 4.1)

FEATURE_NAMES: tuple[str, ...] = (
    "ticks_elapsed",
    "has_obs",
    "obs_count",
    "last_x",
    "last_y",
    "ticks_since_obs",
    "obs_recent",
    "last_heard",
    "heard_share",
    *(f"dist_exit_{i}" for i in range(EXIT_COUNT)),
    *(f"d8_exit_{i}" for i in range(EXIT_COUNT)),
    *(f"dtrack_exit_{i}" for i in range(EXIT_COUNT)),
    "track_span",
    "first_x",
    "first_y",
    "nearest_exit",
    "minotaur_x",
    "minotaur_y",
    *(f"minotaur_dist_exit_{i}" for i in range(EXIT_COUNT)),
)


def schema_description() -> dict:
    return {
        "version": SCHEMA_VERSION,
        "names": list(FEATURE_NAMES),
        "track_length": TRACK_LENGTH,
        "short_window": SHORT_WINDOW,
        "exit_count": EXIT_COUNT,
    }


def schema_fingerprint() -> str:
    """16 hex characters of the SHA-256 of the canonical schema description."""
    canonical = json.dumps(schema_description(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]
