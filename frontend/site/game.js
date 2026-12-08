// Minotaur Maze browser client (SRS FR-G-12 to FR-G-15, Appendix E).
//
// Draws exactly what the server sends: the whole maze, the exits (the active
// one highlighted), the safe zones, the player, and the Minotaur only while the
// server says it is in line of sight, or once the player has escaped. Positions are interpolated between ticks
// for smooth movement; the outcome is always the server's.

import { KeyState, RESULT_TEXT, inputMessage, secondsLeft, validNickname } from "./input.js";

const $ = (id) => document.getElementById(id);
const canvas = $("board");
const ctx = canvas.getContext("2d");
const keys = new KeyState();

const COLORS = {
  wall: "#1d2330",
  floor: "#e8e2d3",
  safe: "#b9dfb4",
  exit: "#8a8f99",
  active: "#f2b705",
  player: "#2463eb",
  minotaur: "#d62828",
};

let game = null; // the current game, from "welcome" onwards
let socket = null;
let sent = null; // the last input message sent
let retried = false;

function wsUrl() {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${location.host}/ws`;
}

function show(view) {
  for (const id of ["start-view", "game-view"]) $(id).hidden = id !== view;
}

function setStatus(text, kind = "") {
  const el = $("status");
  el.textContent = text;
  el.className = kind;
}

async function loadModelLabel() {
  try {
    const response = await fetch("/api/info", { cache: "no-store" });
    if (response.ok) $("model").textContent = (await response.json()).model_version;
  } catch {
    // keep the placeholder; the welcome message sets it too
  }
}

// --- connection ----------------------------------------------------------------

function start(nickname) {
  if (socket) socket.close();
  game = null;
  sent = null;
  keys.clear();
  setStatus("Connecting…");
  $("overlay").hidden = true;
  socket = new WebSocket(wsUrl());
  socket.addEventListener("open", () => socket.send(JSON.stringify({ type: "start", nickname })));
  socket.addEventListener("message", (event) => onMessage(JSON.parse(event.data)));
  socket.addEventListener("close", (event) => onClose(event, nickname));
  socket.addEventListener("error", () => setStatus("Connection error.", "bad"));
}

function onMessage(message) {
  switch (message.type) {
    case "welcome":
      welcome(message);
      break;
    case "state":
      if (game) tick(message);
      break;
    case "end":
      if (game) finish(message);
      break;
    case "error":
      setStatus(`Server: ${message.message}`, "bad");
      break;
  }
}

function onClose(event, nickname) {
  if (game && game.result) return; // the normal close after "end"
  if (event.code === 1013 && !retried) {
    // The server is draining for a rollout (FR-D-18): try once more.
    retried = true;
    setStatus("Server is restarting; retrying…");
    setTimeout(() => start(nickname), 1000);
    return;
  }
  if (game) {
    game.result = "abandoned";
    showOverlay(RESULT_TEXT.abandoned, "The connection was lost.");
  }
  setStatus(event.code === 1008 ? "Disconnected: protocol error." : "Disconnected.", "bad");
}

function sendKeys() {
  if (!socket || socket.readyState !== WebSocket.OPEN || !game || game.result) return;
  const next = keys.current();
  const message = inputMessage(sent, next);
  if (message) {
    socket.send(JSON.stringify(message));
    sent = next;
  }
}

// --- game state ------------------------------------------------------------------

function welcome(message) {
  retried = false;
  const safe = new Set(message.safe_zones.flat().map(([x, y]) => `${x},${y}`));
  game = {
    ...message,
    safe,
    tick: 0,
    player: message.player,
    from: message.player,
    minotaur: message.minotaur,
    lastMinotaur: message.minotaur,
    tickAt: performance.now(),
    interval: 1000 / message.tick_rate,
    // The player does not move on every tick (player.speed below 1), so each
    // step is animated over the recent average time between steps, not one tick.
    moveStart: 0,
    moveDuration: 1000 / message.tick_rate,
    lastMoveAt: null,
    result: null,
  };
  $("model").textContent = message.model_version;
  $("game-build").textContent = message.build;
  show("game-view");
  resize();
  setStatus("Reach the gold exit. Arrow keys or WASD to move, Shift to run.");
  updateTimer();
}

function playerShown(now) {
  const t = Math.min(1, (now - game.moveStart) / game.moveDuration);
  return lerp(game.from, game.player, t);
}

function tick(state) {
  const now = performance.now();
  const [x, y] = state.player;
  if (x !== game.player[0] || y !== game.player[1]) {
    // Smooth the gap between steps, so walking reads as one steady motion.
    const gap = game.lastMoveAt === null ? game.interval : now - game.lastMoveAt;
    const clamped = Math.min(3 * game.interval, Math.max(game.interval, gap));
    game.moveDuration = 0.6 * game.moveDuration + 0.4 * clamped;
    game.from = playerShown(now);
    game.moveStart = now;
    game.lastMoveAt = now;
    game.player = state.player;
  }
  game.lastMinotaur = game.minotaur;
  game.minotaur = state.minotaur;
  game.tick = state.tick;
  game.running = state.running;
  game.tickAt = performance.now();
  updateTimer();
}

function finish(end) {
  game.result = end.result;
  game.tick = end.tick;
  if (end.minotaur) {
    // Revealed after an escape: drawn where it is, not slid from where it was last seen.
    game.minotaur = end.minotaur;
    game.lastMinotaur = end.minotaur;
  }
  updateTimer();
  const detail =
    end.result === "escaped"
      ? `In ${end.duration_s.toFixed(1)} s.`
      : end.result === "caught"
        ? `After ${end.duration_s.toFixed(1)} s.`
        : "";
  showOverlay(RESULT_TEXT[end.result] ?? end.result, detail);
  setStatus("Game over.");
}

function updateTimer() {
  if (!game) return;
  $("timer").textContent = secondsLeft(game.tick, game.max_ticks, game.tick_rate).toFixed(1);
}

function showOverlay(title, detail) {
  $("result-title").textContent = title;
  $("result-detail").textContent = detail;
  $("overlay").hidden = false;
  $("again").focus();
}

// --- drawing ---------------------------------------------------------------------

function resize() {
  if (!game) return;
  const box = $("board-box").getBoundingClientRect();
  const size = Math.max(8, Math.floor(Math.min(box.width / game.maze.width, (window.innerHeight - 170) / game.maze.height)));
  const ratio = window.devicePixelRatio || 1;
  canvas.width = game.maze.width * size * ratio;
  canvas.height = game.maze.height * size * ratio;
  canvas.style.width = `${game.maze.width * size}px`;
  canvas.style.height = `${game.maze.height * size}px`;
  game.cell = size;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
}

function lerp(a, b, t) {
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
}

function drawToken(position, color, size) {
  const [x, y] = position;
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.arc((x + 0.5) * size, (y + 0.5) * size, size * 0.38, 0, Math.PI * 2);
  ctx.fill();
}

function draw(now) {
  requestAnimationFrame(draw);
  if (!game || !game.cell) return;
  const size = game.cell;
  const { grid } = game.maze;
  for (let y = 0; y < grid.length; y++) {
    for (let x = 0; x < grid[y].length; x++) {
      const wall = grid[y][x] === "#";
      ctx.fillStyle = wall ? COLORS.wall : game.safe.has(`${x},${y}`) ? COLORS.safe : COLORS.floor;
      ctx.fillRect(x * size, y * size, size, size);
    }
  }
  const pulse = 0.55 + 0.45 * Math.sin(now / 250);
  for (const exit of game.exits) {
    const [x, y] = exit.cell;
    const active = exit.id === game.active_exit;
    ctx.globalAlpha = active ? pulse : 1;
    ctx.fillStyle = active ? COLORS.active : COLORS.exit;
    ctx.fillRect(x * size + 1, y * size + 1, size - 2, size - 2);
    ctx.globalAlpha = 1;
  }
  const t = Math.min(1, (now - game.tickAt) / game.interval);
  drawToken(playerShown(now), COLORS.player, size);
  if (game.minotaur) {
    // Only when the server says it is in sight (FR-G-13) or the player has escaped;
    // slide only from a visible cell.
    const from = game.lastMinotaur ?? game.minotaur;
    drawToken(lerp(from, game.minotaur, t), COLORS.minotaur, size);
  }
}

// --- wiring ----------------------------------------------------------------------

$("start-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const nickname = validNickname($("nickname").value);
  if (!nickname) {
    $("nickname-error").hidden = false;
    return;
  }
  $("nickname-error").hidden = true;
  localStorage.setItem("minotaur-nickname", nickname);
  retried = false;
  start(nickname);
});

$("again").addEventListener("click", () => {
  retried = false;
  start(validNickname($("nickname").value) ?? "player");
});

for (const type of ["keydown", "keyup"]) {
  window.addEventListener(type, (event) => {
    if (!game || event.target instanceof HTMLInputElement) return;
    if (keys.handle(type, event.key, event.shiftKey)) {
      event.preventDefault();
      sendKeys();
    }
  });
}
window.addEventListener("blur", () => {
  keys.clear();
  sendKeys();
});
window.addEventListener("resize", resize);

$("nickname").value = localStorage.getItem("minotaur-nickname") ?? "";
loadModelLabel();
requestAnimationFrame(draw);
