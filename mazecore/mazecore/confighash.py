"""The gameplay configuration fingerprint (SRS Appendix D, "Configuration check").

Both the game and the minotaur images bake in ``config/game.yaml`` and
``levels/maze.json`` (FR-D-24). During a rollout a game pod of one build can
call a minotaur pod of another; the fingerprint lets the service refuse a
decision made under a different configuration (HTTP 409), so the game falls
back to its own rule-based policy instead.

``config_hash`` is the first 16 hexadecimal characters of the SHA-256 of the
canonical JSON (keys sorted, no whitespace) of::

    {"config": <parsed config/game.yaml>, "level": <parsed levels/maze.json>}

It is computed from the parsed files, so comments and formatting do not
change it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from mazecore.maze import DEFAULT_CONFIG_PATH, DEFAULT_MAZE_PATH

HASH_LENGTH = 16


def fingerprint(config: Any, level: Any) -> str:
    """The fingerprint of an already-parsed config and maze file."""
    canonical = json.dumps({"config": config, "level": level}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:HASH_LENGTH]


def config_hash(
    config_path: Path | str = DEFAULT_CONFIG_PATH, maze_path: Path | str = DEFAULT_MAZE_PATH
) -> str:
    """The fingerprint of the files this process runs with."""
    config = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    level = json.loads(Path(maze_path).read_text(encoding="utf-8"))
    return fingerprint(config, level)
