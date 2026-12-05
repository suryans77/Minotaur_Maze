// Unit tests for the client's input handling: node --test frontend/test
import assert from "node:assert/strict";
import { test } from "node:test";

import { KeyState, inputMessage, secondsLeft, validNickname } from "../site/input.js";

test("holding a key sends one message; releasing it another", () => {
  const keys = new KeyState();
  keys.handle("keydown", "ArrowUp", false);
  const first = inputMessage(null, keys.current());
  assert.deepEqual(first, { type: "input", direction: "up", running: false });
  assert.equal(inputMessage(keys.current(), keys.current()), null); // key repeat: no message
  const held = keys.current();
  keys.handle("keyup", "ArrowUp", false);
  assert.deepEqual(inputMessage(held, keys.current()), { type: "input", direction: null, running: false });
});

test("the most recent direction still held wins", () => {
  const keys = new KeyState();
  keys.handle("keydown", "ArrowLeft", false);
  keys.handle("keydown", "w", false);
  assert.equal(keys.current().direction, "up");
  keys.handle("keyup", "w", false);
  assert.equal(keys.current().direction, "left");
});

test("shift means running", () => {
  const keys = new KeyState();
  keys.handle("keydown", "Shift", true);
  keys.handle("keydown", "ArrowRight", true);
  assert.deepEqual(keys.current(), { direction: "right", running: true });
  keys.handle("keyup", "Shift", false);
  assert.equal(keys.current().running, false);
});

test("other keys are not ours", () => {
  assert.equal(new KeyState().handle("keydown", "Enter", false), false);
});

test("nickname rules match the protocol", () => {
  assert.equal(validNickname("  ana  "), "ana");
  assert.equal(validNickname("bot_1-x"), "bot_1-x");
  assert.equal(validNickname(""), null);
  assert.equal(validNickname("x".repeat(21)), null);
  assert.equal(validNickname("<b>"), null);
});

test("time left counts down from the limit", () => {
  assert.equal(secondsLeft(0, 450, 10), 45);
  assert.equal(secondsLeft(445, 450, 10), 0.5);
  assert.equal(secondsLeft(460, 450, 10), 0);
});
