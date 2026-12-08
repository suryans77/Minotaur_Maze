"""Where the repository is, and the two non-package code trees the harness uses.

The simulation harness (``trainer.harness``) plays games with the game
server's own session engine (``game/app/session.py``, ``game/app/rules.py``)
and the sim bots' own policies (``simbots/simbots/bots.py``), so the gates
run the real rules and the real bots, never a second copy. Both projects are
applications (``package = false``), not installable packages, so their
directories are put on ``sys.path`` here, once. Neither imports anything
beyond ``mazecore`` and ``pydantic`` for these modules.

``MINOTAUR_REPO_ROOT`` overrides the location (the model image sets it).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(os.environ.get("MINOTAUR_REPO_ROOT") or Path(__file__).resolve().parents[2])

for tree in (REPO_ROOT / "game", REPO_ROOT / "simbots"):
    if str(tree) not in sys.path:
        sys.path.append(str(tree))
