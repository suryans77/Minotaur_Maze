"""Client message parsing, held keys and taps, and the rate meter (SRS Appendix E, NFR-09)."""

from __future__ import annotations

import json

import pytest
from mazecore.movement import Direction, PlayerInput

from app.protocol import HeldKeys, Input, ProtocolViolation, RateMeter, Start, parse_frame


def frame(**data) -> str:
    return json.dumps(data)


def test_start_messages():
    assert parse_frame(frame(type="start", nickname=" ana ")) == Start("ana", None)
    assert parse_frame(frame(type="start", nickname="bot_1", bot_style=None)) == Start("bot_1", None)
    assert parse_frame(frame(type="start", nickname="x", bot_style="backtracker")) == Start(
        "x", "backtracker"
    )


def test_input_messages():
    assert parse_frame(frame(type="input", direction="up", running=True)) == Input(Direction.UP, True)
    assert parse_frame(frame(type="input", direction=None, running=False)) == Input(None, False)


@pytest.mark.parametrize(
    "text",
    [
        "nope",
        "[]",
        '"start"',
        frame(kind="start"),
        frame(type="hello"),
        frame(type="start"),
        frame(type="start", nickname="a" * 21),
        frame(type="start", nickname="   "),
        frame(type="start", nickname="<script>"),
        frame(type="start", nickname=5),
        frame(type="start", nickname="a", bot_style="speedy"),
        frame(type="start", nickname="a", extra=1),
        frame(type="input", direction="north", running=False),
        frame(type="input", direction="up", running="yes"),
        frame(type="input", direction="up"),
        frame(type="input", direction="up", running=False, x=1, y=2),
        frame(type="input", direction="up", running=False, pad="x" * 1100),
    ],
)
def test_violations(text):
    with pytest.raises(ProtocolViolation):
        parse_frame(text)


def test_binary_frames_are_violations():
    with pytest.raises(ProtocolViolation):
        parse_frame(None, b"\x00")


def test_held_keys_apply_every_tick():
    keys = HeldKeys()
    keys.update(Input(Direction.LEFT, True))
    assert keys.take() == PlayerInput(Direction.LEFT, True)
    assert keys.take() == PlayerInput(Direction.LEFT, True)


def test_a_tap_shorter_than_a_tick_is_applied_once():
    keys = HeldKeys()
    keys.update(Input(Direction.UP, False))
    keys.update(Input(None, False))  # released before the tick
    assert keys.take() == PlayerInput(Direction.UP, False)
    assert keys.take() == PlayerInput(None, False)


def test_a_tap_keeps_the_running_value_it_was_sent_with():
    keys = HeldKeys()
    keys.update(Input(Direction.DOWN, True))
    keys.update(Input(None, False))
    assert keys.take() == PlayerInput(Direction.DOWN, True)


def test_held_leaves_a_pending_tap_for_the_next_move_tick():
    keys = HeldKeys()
    keys.update(Input(Direction.UP, False))
    keys.update(Input(None, False))
    assert keys.held() == PlayerInput(None, False)  # not a player move tick
    assert keys.take() == PlayerInput(Direction.UP, False)  # the tap survives to the next one


def test_coalesced_messages_update_keys_but_register_no_tap():
    keys = HeldKeys()
    keys.update(Input(Direction.UP, False), register_tap=False)
    keys.update(Input(None, False), register_tap=False)
    assert keys.take() == PlayerInput(None, False)


def test_rate_meter_counts_a_sliding_second():
    now = [0.0]
    meter = RateMeter(clock=lambda: now[0])
    assert [meter.hit() for _ in range(3)] == [1, 2, 3]
    now[0] = 0.5
    assert meter.hit() == 4
    now[0] = 1.2  # the first three are older than one second
    assert meter.hit() == 2
