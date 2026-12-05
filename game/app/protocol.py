"""The client side of the game WebSocket protocol (SRS Appendix E, NFR-09).

Parses client frames strictly, keeps the player's held keys and taps, and
meters the message rate. Anything that breaks the protocol raises
``ProtocolViolation``; the connection is then closed with 1008 and a game in
progress ends as ``abandoned`` (FR-G-19).

Violations:

* a binary frame, a frame over 1 KB, or invalid JSON;
* an unknown ``type``, or a missing, extra or invalid field;
* ``input`` before ``start``, or a second ``start`` (checked by the runtime);
* flooding: more than 100 messages in any one-second window.

Up to 20 messages in any one-second window are handled normally. Beyond that,
``input`` messages are coalesced: each still replaces the held keys, but none
registers a tap, so fast tapping never ends a game.
"""

from __future__ import annotations

import json
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from mazecore.decision_api import BOT_STYLES
from mazecore.movement import Direction, InvalidInput, PlayerInput

MAX_FRAME_BYTES = 1024
TAP_RATE = 20  # messages per second handled in full
FLOOD_RATE = 100  # more than this per second is a violation
WINDOW_SECONDS = 1.0
NICKNAME = re.compile(r"[A-Za-z0-9 _-]{1,20}")


class ProtocolViolation(ValueError):
    """The client broke the protocol (Appendix E)."""


@dataclass(frozen=True)
class Start:
    nickname: str
    bot_style: str | None


@dataclass(frozen=True)
class Input:
    direction: Direction | None
    running: bool


def _object(text: str) -> dict[str, Any]:
    if len(text.encode("utf-8")) > MAX_FRAME_BYTES:
        raise ProtocolViolation(f"frame larger than {MAX_FRAME_BYTES} bytes")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ProtocolViolation("invalid JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("type"), str):
        raise ProtocolViolation("every frame must be a JSON object with a string 'type'")
    return data


def _fields(data: dict[str, Any], required: set[str], optional: set[str] = frozenset()) -> None:
    keys = set(data) - {"type"}
    missing, extra = required - keys, keys - required - optional
    if missing or extra:
        raise ProtocolViolation(f"{data['type']}: missing {sorted(missing)}, unexpected {sorted(extra)}")


def parse_frame(text: str | None, binary: bytes | None = None) -> Start | Input:
    """One client frame as a ``Start`` or ``Input`` message."""
    if text is None:
        size = 0 if binary is None else len(binary)
        raise ProtocolViolation(f"frames must be text, got {size} bytes of binary")
    data = _object(text)
    kind = data["type"]
    if kind == "start":
        _fields(data, {"nickname"}, {"bot_style"})
        nickname = data["nickname"]
        if not isinstance(nickname, str) or not NICKNAME.fullmatch(nickname.strip(" ")):
            raise ProtocolViolation("nickname must be 1-20 letters, digits, spaces, '_' or '-'")
        style = data.get("bot_style")
        if style is not None and style not in BOT_STYLES:
            raise ProtocolViolation(f"bot_style must be one of {list(BOT_STYLES)} or null")
        return Start(nickname.strip(" "), style)
    if kind == "input":
        _fields(data, {"direction", "running"})
        running = data["running"]
        if not isinstance(running, bool):
            raise ProtocolViolation("running must be true or false")
        try:
            direction = None if data["direction"] is None else Direction.parse(data["direction"])
        except InvalidInput as exc:
            raise ProtocolViolation(str(exc)) from exc
        return Input(direction, running)
    raise ProtocolViolation(f"unknown message type {kind!r}")


class RateMeter:
    """Messages received in the last second, as a sliding window."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._times: deque[float] = deque()

    def hit(self) -> int:
        """Record one message; return how many arrived in the last second, this one included."""
        now = self._clock()
        self._times.append(now)
        while self._times and self._times[0] <= now - WINDOW_SECONDS:
            self._times.popleft()
        return len(self._times)


class HeldKeys:
    """The keys the player is holding, plus a tap shorter than a tick (Appendix E,
    "Applying input at a tick")."""

    def __init__(self) -> None:
        self.direction: Direction | None = None
        self.running = False
        self._tap: Input | None = None

    def update(self, message: Input, *, register_tap: bool = True) -> None:
        self.direction, self.running = message.direction, message.running
        if message.direction is not None and register_tap:
            self._tap = message

    def held(self) -> PlayerInput:
        """The held keys, leaving any pending tap for a later tick."""
        return PlayerInput(self.direction, self.running)

    def take(self) -> PlayerInput:
        """The input for this tick: the held keys, or else a tap received since
        the previous tick and already released. A tap is applied once."""
        tap, self._tap = self._tap, None
        if self.direction is not None:
            return PlayerInput(self.direction, self.running)
        if tap is not None:
            return PlayerInput(tap.direction, tap.running)
        return PlayerInput(None, self.running)
