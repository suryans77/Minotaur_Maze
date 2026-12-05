"""The Minotaur decision API schema (SRS Appendix D, FR-M-24).

Shared by the minotaur service, which validates requests and builds
responses, and the game server, which builds requests and validates
responses. Both sides are strict: every field is required, types are not
coerced (``true`` is not an integer, ``"3"`` is not a number), and any field
not listed here is rejected. The request schema is how FR-G-04 is enforced:
it has no field for the active exit or for the player's unseen position.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, model_validator

BOT_STYLES = ("exit_rusher", "backtracker", "right_turner", "random_walker")
DIRECTIONS = ("up", "right", "down", "left")
MODES = ("chase", "hunt", "patrol")
MAX_MEMORY_BYTES = 4096  # "at most 4 KB as JSON"
DEADLINE_SECONDS = 0.050  # FR-M-22

BotStyle = Literal["exit_rusher", "backtracker", "right_turner", "random_walker"]
Move = Literal["up", "right", "down", "left"]
CellModel = Annotated[list[StrictInt], Field(min_length=2, max_length=2)]


def memory_size(memory: Any) -> int:
    """The size of a ``memory`` object as compact JSON, in bytes."""
    return len(json.dumps(memory, separators=(",", ":")).encode("utf-8"))


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class DecisionRequest(_Strict):
    # Logging only: they label the minotaur_decision event and never influence a decision.
    game_id: StrictStr = Field(min_length=1, max_length=64)
    source: Literal["human", "bot"]
    bot_style: BotStyle | None
    # Checked by the service against its own; never used in a decision.
    config_hash: StrictStr = Field(pattern=r"^[0-9a-f]{16}$")
    tick: StrictInt = Field(ge=1)
    minotaur: CellModel
    idle_ticks: StrictInt = Field(ge=0)
    sighting: CellModel | None
    noise: CellModel | None
    memory: dict[str, Any] | None

    @model_validator(mode="after")
    def _bot_style_matches_source(self) -> DecisionRequest:
        if (self.source == "bot") != (self.bot_style is not None):
            raise ValueError("bot_style must be null exactly when source is human")
        return self


class DecisionResponse(_Strict):
    move: Move | None
    mode: Literal["chase", "hunt", "patrol"]
    predicted_exit: StrictInt | None = Field(ge=0)
    exit_confidence: StrictFloat | None = Field(ge=0.0, le=1.0)
    intercept_cell: CellModel | None
    model_version: StrictStr = Field(min_length=1, max_length=64)
    memory: dict[str, Any]

    @model_validator(mode="after")
    def _memory_fits(self) -> DecisionResponse:
        if memory_size(self.memory) > MAX_MEMORY_BYTES:
            raise ValueError(f"memory is larger than {MAX_MEMORY_BYTES} bytes as JSON")
        return self


class Health(_Strict):
    status: Literal["ok"]
    service: Literal["minotaur"]
    build: StrictStr
    model_version: StrictStr
    config_hash: StrictStr
