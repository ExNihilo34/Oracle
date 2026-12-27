// What the logo in the sidebar's status row says about Oracle, and how it moves, worked out without
// a page so it can be tested (tests/web/statusmark.test.mjs). ui/statusmark.js draws it. The iPhone app
// has the same states and speeds (StatusLook in ios/Oracle/Design/LogoMark.swift): change both.
//
// Each state has a shape of its own, so it can be told without its colour and while nothing moves:
//   'ready'     Oracle answers: the whole logo, turning slowly. Also when the model isn't in memory: it
//               loads by itself with the next message, so nothing is disconnected.
//   'working'   a reply is being written: the whole logo with a dot in the middle, turning fast
//   'starting'  connecting, llama.cpp is starting, or the model is loading: three quarters of the ring
//   'retrying'  the connection dropped and is tried again: the ring in pieces
//   'offline'   Oracle can't be reached: the ring in pieces, crossed out, still
//   'problem'   the model couldn't load or llama.cpp stopped: an exclamation mark in the ring, still
//   'empty'     no model is chosen: a thin grey ring, still
import { modelLine } from './modelline.js';

/** @returns {{look: string, words: string}} */
export function statusMark({ status, connection, chats } = {}) {
  if (connection === 'offline') return { look: 'offline', words: 'Can’t reach your PC.' };
  if (connection === 'reconnecting') return { look: 'retrying', words: 'Reconnecting to your PC.' };
  if (!status) return { look: 'starting', words: 'Connecting to your PC.' };
  const line = modelLine(status);
  const m = status.model || {};
  if (line.kind === 'none') return { look: 'empty', words: 'No model chosen.' };
  if (line.kind === 'failed') return { look: 'problem', words: 'The model couldn’t load.' };
  if (line.kind === 'stopped') return { look: 'problem', words: 'llama.cpp stopped.' };
  if (line.kind === 'loading') return { look: 'starting', words: 'The model is loading.' };
  if (m.state === 'downloading') return { look: 'starting', words: 'The model is downloading.' };
  // (A chat that waits for the person's answer has its own mark in the list: Oracle isn't at work then.)
  if ((chats || []).some((c) => c.generating && !c.asking)) return { look: 'working', words: 'Writing a reply.' };
  if (line.kind === 'waiting') return { look: 'starting', words: 'llama.cpp waits. Check the Mac’s screen.' };
  // ("stopped" without a problem is the moment before llama.cpp starts, see modelLine.)
  if (line.kind === 'starting' || (m.state === 'unloaded' && !line.kind)) return { look: 'starting', words: 'Oracle is starting.' };
  if (line.kind === 'unloaded' || line.kind === 'idle') return { look: 'ready', words: 'Connected. The model loads when you send.' };
  return { look: 'ready', words: 'Connected.' };
}

// turn, colors, blink: seconds for one clockwise turn, once through the colours, and one blink.
// low: how dark a blink gets. glow: how strong the light behind the logo is at its brightest.
// fps: as few pictures a second as still look smooth at 16 px, since the graphics card also runs the model.
export const MOTION = {
  ready: { turn: 8, colors: 24, blink: 4, low: 0.55, glow: 0.45, fps: 12 },
  working: { turn: 1.6, colors: 6, blink: 1, low: 0.45, glow: 0.8, fps: 24 },
  starting: { turn: 2.4, colors: 0, blink: 1.6, low: 0.45, glow: 0.4, fps: 24 },
  retrying: { turn: 5, colors: 0, blink: 1.2, low: 0.5, glow: 0.3, fps: 12 },
};

// Green, teal, blue, violet and back. Never amber or red: those mean something.
const COLORS = [[61, 214, 140], [63, 208, 201], [91, 184, 245], [161, 140, 247], [91, 184, 245], [63, 208, 201]];

/** The colour at a place in the cycle (0..1), as [r, g, b]. */
export function colorAt(place) {
  const x = (((place % 1) + 1) % 1) * COLORS.length;
  const i = Math.floor(x) % COLORS.length;
  const next = COLORS[(i + 1) % COLORS.length];
  return COLORS[i].map((v, k) => Math.round(v + (next[k] - v) * (x - Math.floor(x))));
}

/** Where the movement stands: turn, color and blink each run from 0 to 1 and start again. */
export const START = Object.freeze({ turn: 0, color: 0, blink: 0 });

/** The next place after `seconds`. It goes on from where it was, so a change of state never jumps. */
export function advance(at, look, seconds) {
  const m = MOTION[look];
  if (!m) return START;
  const dt = Math.max(0, Math.min(0.25, seconds)); // (after a pause it goes on, it doesn't catch up)
  return {
    turn: (at.turn + dt / m.turn) % 1,
    color: m.colors ? (at.color + dt / m.colors) % 1 : at.color,
    blink: (at.blink + dt / m.blink) % 1,
  };
}

/** What to draw there: degrees clockwise, colour (null: the state's own, from the CSS), light 0..1, glow 0..1. */
export function frame(at, look) {
  const m = MOTION[look];
  if (!m) return { angle: 0, color: null, light: 1, glow: 0 };
  const bright = 0.5 + 0.5 * Math.cos(at.blink * 2 * Math.PI);
  return {
    angle: at.turn * 360,
    color: m.colors ? colorAt(at.color) : null,
    light: m.low + (1 - m.low) * bright,
    glow: m.glow * (0.25 + 0.75 * bright),
  };
}
