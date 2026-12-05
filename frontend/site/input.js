// Keyboard state -> the "input" messages of the game protocol (SRS Appendix E).
//
// The server is authoritative: the client only reports which keys are held.
// It sends a message only when the held state changes, so holding a key costs
// one message, and a tap (press + release) costs two.

export const KEY_DIRECTIONS = Object.freeze({
  ArrowUp: "up",
  ArrowRight: "right",
  ArrowDown: "down",
  ArrowLeft: "left",
  w: "up",
  d: "right",
  s: "down",
  a: "left",
  W: "up",
  D: "right",
  S: "down",
  A: "left",
});

export class KeyState {
  constructor() {
    this.pressed = []; // directions held, most recent last
    this.shift = false;
  }

  /** Handle a key event; returns true if it is one of ours (so the page should not scroll). */
  handle(type, key, shiftKey) {
    const down = type === "keydown";
    if (key === "Shift") {
      this.shift = down;
      return true;
    }
    this.shift = Boolean(shiftKey);
    const direction = KEY_DIRECTIONS[key];
    if (!direction) return false;
    this.pressed = this.pressed.filter((d) => d !== direction);
    if (down) this.pressed.push(direction);
    return true;
  }

  /** Release everything, e.g. when the window loses focus. */
  clear() {
    this.pressed = [];
    this.shift = false;
  }

  /** The keys held now: the most recently pressed direction still held, and Shift. */
  current() {
    const direction = this.pressed.length ? this.pressed[this.pressed.length - 1] : null;
    return { direction, running: this.shift };
  }
}

/** The input message to send, or null if the held state has not changed. */
export function inputMessage(previous, next) {
  if (previous && previous.direction === next.direction && previous.running === next.running) return null;
  return { type: "input", direction: next.direction, running: next.running };
}

/** Nickname rules from the protocol: 1-20 letters, digits, spaces, "_" or "-". */
export function validNickname(raw) {
  const name = String(raw ?? "").trim();
  return /^[A-Za-z0-9 _-]{1,20}$/.test(name) ? name : null;
}

/** Seconds left in the game, from the server's tick (FR-G-18). */
export function secondsLeft(tick, maxTicks, tickRate) {
  return Math.max(0, (maxTicks - tick) / tickRate);
}

export const RESULT_TEXT = Object.freeze({
  escaped: "You escaped!",
  caught: "The Minotaur caught you.",
  timeout: "Time is up.",
  abandoned: "Game abandoned.",
});
