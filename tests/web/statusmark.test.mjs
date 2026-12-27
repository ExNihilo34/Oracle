// ui/statusmarkstate.js: what the logo in the sidebar's status row says, and how it moves
// (node --test tests/web/statusmark.test.mjs).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { statusMark, MOTION, START, advance, frame, colorAt } from '../../oracle/web/assets/ui/statusmarkstate.js';

const at = (state, more = {}, server = { state: 'running' }) =>
  statusMark({ connection: 'ok', status: { model: { id: 'gemma', name: 'Gemma', state }, server }, chats: [], ...more });

test('a model that is not in memory is still "connected": it loads with the next message', () => {
  assert.deepEqual(at('loaded'), { look: 'ready', words: 'Connected.' });
  for (const state of ['unloaded', 'sleeping']) {
    assert.equal(at(state).look, 'ready');
    assert.match(at(state).words, /^Connected\. The model loads when you send/);
  }
});

test('right after a start it says "starting", never that the connection is gone', () => {
  assert.equal(statusMark({ status: null, connection: 'connecting' }).look, 'starting');
  assert.equal(statusMark({ status: null, connection: 'ok', chats: null }).look, 'starting');
  for (const server of ['stopped', 'starting', 'restarting']) assert.equal(at('unloaded', {}, { state: server }).look, 'starting');
  assert.equal(at('loading').look, 'starting');
  assert.match(at('unloaded', {}, { state: 'starting', waiting: true }).words, /Mac’s screen/);
});

test('a dropped connection comes before everything else', () => {
  const chats = [{ generating: true }];
  assert.equal(at('loaded', { connection: 'reconnecting', chats }).look, 'retrying');
  assert.equal(at('loaded', { connection: 'offline', chats }).look, 'offline');
});

test('working while a reply is written, but not while a chat waits for an answer', () => {
  assert.equal(at('loaded', { chats: [{}, { generating: true }] }).look, 'working');
  assert.equal(at('loaded', { chats: [{ generating: true, asking: true }] }).look, 'ready');
});

test('problems and no model have looks of their own', () => {
  assert.equal(at('failed').look, 'problem');
  assert.equal(at('unloaded', {}, { state: 'error', message: 'x' }).look, 'problem');
  assert.equal(statusMark({ connection: 'ok', status: { model: {}, server: { state: 'running' } } }).look, 'empty');
});

test('it turns clockwise, at the speed of its state, and never jumps', () => {
  let p = START;
  for (let i = 0; i < 20; i++) p = advance(p, 'ready', 0.1);
  assert.ok(Math.abs(frame(p, 'ready').angle - 90) < 1e-6); // 2 of 8 seconds: a quarter turn
  assert.ok(frame(advance(p, 'working', 0.1), 'working').angle > 90);
  assert.ok(frame(advance(p, 'ready', 3600), 'ready').angle < 105, 'it caught up after a pause');
  assert.equal(advance(p, 'ready', -5).turn, p.turn);
});

test('what stands still stands upright', () => {
  for (const look of ['offline', 'problem', 'empty']) {
    assert.equal(MOTION[look], undefined);
    assert.deepEqual(frame(advance({ turn: 0.4, color: 0.4, blink: 0.4 }, look, 1), look), { angle: 0, color: null, light: 1, glow: 0 });
  }
});

test('it never blinks faster than twice a second, and the calm state draws few pictures', () => {
  for (const m of Object.values(MOTION)) assert.ok(m.blink >= 0.5 && m.fps <= 24);
  assert.ok(MOTION.ready.fps <= 12);
});

test('the colours start at Oracle’s green, close the circle and stay clear of amber and red', () => {
  assert.deepEqual(colorAt(0), [61, 214, 140]);
  assert.deepEqual(colorAt(1), colorAt(0));
  for (let x = 0; x < 1; x += 0.01) {
    const [r, g, b] = colorAt(x);
    assert.ok(r < Math.max(g, b), `${r},${g},${b}`);
  }
  assert.equal(frame(START, 'starting').color, null);
});
