// ui/modelline.js: the line under the message box about the model, and the model button's
// "not loaded" look (node --test tests/web/modelline.test.mjs).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { modelLine, modelIdle, serverProblem, MODEL_LINE_TEXT, MODELS_HIDDEN_TEXT } from '../../oracle/web/assets/ui/modelline.js';

const st = (model, server = { state: 'running' }, extra = {}) => ({ model, server, ...extra });
const gemma = (state) => ({ id: 'gemma', name: 'Gemma 4 26B-A4B', state });

test('a loaded model needs no line, and no status yet says nothing', () => {
  assert.deepEqual(modelLine(st(gemma('loaded'))), { kind: '' });
  assert.deepEqual(modelLine(null), { kind: '' });
  assert.equal(modelIdle(''), false);
});

test('an unloaded model says so, and that sending loads it', () => {
  assert.equal(modelLine(st(gemma('unloaded'))).kind, 'unloaded');
  assert.equal(modelIdle('unloaded'), true);
  assert.match(MODEL_LINE_TEXT.unloaded, /unloaded/);
  assert.match(MODEL_LINE_TEXT.unloaded, /loads when you send/);
});

test('a model that Oracle had to unload says why', () => {
  const message = 'MacBook Air stopped lending its memory to Gemma, so the model was unloaded.';
  assert.deepEqual(modelLine(st({ ...gemma('unloaded'), message })), { kind: 'unloaded', message });
  assert.deepEqual(modelLine(st({ ...gemma('unloaded'), message: '' })), { kind: 'unloaded' });
});

test('a model llama.cpp unloaded while idle ("sleeping") counts as unloaded too', () => {
  assert.equal(modelLine(st(gemma('sleeping'))).kind, 'idle');
  assert.equal(modelIdle('idle'), true);
  assert.match(MODEL_LINE_TEXT.idle, /unloaded while idle/);
});

test('loading, no model and a failed load keep their own lines', () => {
  assert.equal(modelLine(st(gemma('loading'))).kind, 'loading');
  assert.equal(modelLine(st({})).kind, 'none');
  assert.equal(modelLine(st(gemma('failed'))).kind, 'failed');
  // (the button has its own look for these: the ring, the warning colour)
  for (const kind of ['loading', 'none', 'failed']) assert.equal(modelIdle(kind), false);
});

test('llama.cpp stopped with a problem: the line says so instead of "unloaded"', () => {
  const line = modelLine(st(gemma('unloaded'), { state: 'error', message: 'llama.cpp stopped while starting (exit code 1).' }));
  assert.deepEqual(line, { kind: 'stopped', message: 'llama.cpp stopped while starting (exit code 1).' });
  assert.equal(modelIdle('stopped'), true);
  assert.match(MODEL_LINE_TEXT.stopped, /llama\.cpp stopped/);
  // A model that is loading or failed says that first; no model chosen says that first.
  assert.equal(modelLine(st(gemma('loading'), { state: 'error' })).kind, 'loading');
  assert.equal(modelLine(st({}, { state: 'error' })).kind, 'none');
});

test('llama.cpp starting: "Starting llama.cpp…", not "unloaded"', () => {
  assert.equal(modelLine(st(gemma('unloaded'), { state: 'starting' })).kind, 'starting');
  assert.equal(modelLine(st(gemma('unloaded'), { state: 'restarting' })).kind, 'starting');
  // A Mac holds it until a question on its screen is answered: the line says so.
  assert.equal(modelLine(st(gemma('unloaded'), { state: 'starting', waiting: true })).kind, 'waiting');
  assert.equal(modelIdle('waiting'), true);
  assert.equal(modelIdle('starting'), true);
});

test('the moment before llama.cpp starts ("stopped" without a problem) says nothing', () => {
  assert.equal(modelLine(st(gemma('unloaded'), { state: 'stopped' })).kind, '');
  assert.equal(serverProblem(st(gemma('unloaded'), { state: 'stopped' })), '');
});

test('while another machine’s chats are shown, its model counts, not this machine’s llama.cpp', () => {
  const linked = { sync: { state: 'linked', home: 'mini' } };
  assert.equal(modelLine(st(gemma('unloaded'), { state: 'error', message: 'x' }, linked)).kind, 'unloaded');
  assert.equal(modelLine(st(gemma('loaded'), { state: 'stopped' }, linked)).kind, '');
  assert.equal(modelLine(st(gemma('unloaded'), { state: 'stopped' }, linked)).kind, 'unloaded');
  assert.equal(serverProblem(st(gemma('unloaded'), { state: 'error', message: 'x' }, linked)), '');
});

test('model lists explain that llama.cpp stopped, so its models are missing, not deleted', () => {
  assert.equal(serverProblem(st({}, { state: 'error', message: 'Windows blocked a folder link.' })), 'Windows blocked a folder link.');
  assert.equal(serverProblem(st({}, { state: 'error' })), 'llama.cpp stopped.');
  assert.equal(serverProblem(st({}, { state: 'running' })), '');
  assert.equal(serverProblem(null), '');
  assert.match(MODELS_HIDDEN_TEXT, /Nothing was deleted/);
});

// Oracle 3.1.1: on a machine that shows another one's chats, the list is that machine's, and
// `where` says where each model runs as seen from here.
test('the models of the machine whose chats are shown run there, and this one\'s here', async () => {
  const { machineOf } = await import('../../oracle/web/assets/ui/modelline.js');
  const mac = { id: 'mac000000000', name: 'Mac mini' };
  const home = { id: 'gemma', name: 'Gemma', source: 'folder', where: mac };
  const mine = { id: 'qwen@badc0de01234', name: 'Qwen', source: 'machine', machine: { id: 'badc0de01234', name: 'Gaming PC' }, where: null };
  assert.deepEqual(machineOf(home), mac);
  assert.equal(machineOf(mine), null);
  assert.deepEqual(machineOf({ id: 'x', source: 'machine', machine: mac }), mac);  // (no `where`: as before)
});
