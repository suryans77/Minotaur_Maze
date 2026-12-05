"""Structured event log: one JSON object per line on stdout (SRS 8.1, Appendix B).

Filebeat collects container stdout and Logstash parses each line, so every
event must be a single line of JSON that starts with ``{``. Logstash drops
any line without ``ts``, ``event`` and ``service``.

Appendix B common fields, in this order, then the event-specific fields:

* every event: ``ts, event, service, build, model_version``;
* game events (``game_id`` given) also: ``game_id, source, bot_style``.
  ``source`` is required (``human`` or ``bot``); ``bot_style`` is required for
  bot games and ``null`` for human ones.

Events outside a game (``http_request``, an ``error`` outside a game) leave
the three game fields out entirely. Pod identity is not logged here: Filebeat
adds it from Kubernetes metadata.

This module does not decide which event types exist; that is the SRS
Appendix B contract. It only guarantees the envelope.
"""

from __future__ import annotations

import json
import sys
import threading
import traceback
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, TextIO

from mazecore.buildinfo import BuildInfo

BASE_FIELDS = ("ts", "event", "service", "build", "model_version")
GAME_FIELDS = ("game_id", "source", "bot_style")
COMMON_FIELDS = BASE_FIELDS + GAME_FIELDS
SOURCES = frozenset({"human", "bot"})


def utc_timestamp() -> str:
    """ISO 8601 UTC with milliseconds, e.g. ``2026-11-30T12:00:00.123Z``."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class EventLog:
    """Writes Appendix B events for one service."""

    def __init__(
        self,
        service: str,
        info: BuildInfo,
        stream: TextIO | None = None,
        clock: Callable[[], str] = utc_timestamp,
        model_version: Callable[[], str] | None = None,
    ) -> None:
        self.service = service
        self.info = info
        self._stream = stream
        self._clock = clock
        # The game server's model label changes at runtime (SRS Appendix E,
        # "Version labels"); other services report a fixed one.
        self._model_version = model_version if model_version is not None else (lambda: info.model_version)
        self._lock = threading.Lock()

    @property
    def stream(self) -> TextIO:
        # Resolved at write time so pytest's capsys and uvicorn's stdout both work.
        return self._stream if self._stream is not None else sys.stdout

    def emit(
        self,
        event: str,
        *,
        game_id: str | None = None,
        source: str | None = None,
        bot_style: str | None = None,
        decision_model_version: str | None = None,
        **fields: Any,
    ) -> dict[str, Any]:
        """Write one event and return it as written. Pass ``game_id`` (with
        ``source``, and ``bot_style`` for bots) for a game event; omit all
        three for an event outside a game. ``decision_model_version`` is the
        one exception to the fixed common fields: an event about one specific
        decision (``prediction_outcome``) carries that decision's model
        version instead of the service's current one (SRS Appendix B)."""
        if not event:
            raise ValueError("event type must be a non-empty string")
        clash = set(fields) & set(COMMON_FIELDS)
        if clash:
            raise ValueError(f"common fields cannot be overridden: {sorted(clash)}")
        record: dict[str, Any] = {
            "ts": self._clock(),
            "event": event,
            "service": self.service,
            "build": self.info.build,
            "model_version": (
                self._model_version() if decision_model_version is None else decision_model_version
            ),
        }
        if game_id is None:
            if source is not None or bot_style is not None:
                raise ValueError("source and bot_style belong to game events; pass game_id too")
        else:
            if source not in SOURCES:
                raise ValueError(f"game events need source in {sorted(SOURCES)}, got {source!r}")
            if (source == "bot") != (bot_style is not None):
                raise ValueError("bot_style is required for bot games and must be omitted for human ones")
            record.update(game_id=game_id, source=source, bot_style=bot_style)
        record.update(fields)
        line = json.dumps(record, separators=(",", ":"), default=str)
        with self._lock:
            self.stream.write(line + "\n")
            self.stream.flush()
        return record

    def error(self, message: str, exc: BaseException | None = None, **fields: Any) -> dict[str, Any]:
        """The Appendix B ``error`` event: ``message`` and ``stack``."""
        stack = "".join(traceback.format_exception(exc)) if exc is not None else None
        return self.emit("error", message=message, stack=stack, **fields)

    def http_request(self, method: str, path: str, status: int, latency_ms: float) -> dict[str, Any]:
        """The Appendix B ``http_request`` event (an event outside a game)."""
        return self.emit(
            "http_request", method=method, path=path, status=status, latency_ms=round(latency_ms, 2)
        )
