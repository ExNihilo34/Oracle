// Unit tests for oracle/web/assets/ui/context.js (the Context button's words, the sizes a model
// offers and the call to the PC).   node --test tests/web/
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  T, SIZES, AUTO, MAX, contextSupported, shortSize, modelContext, choiceLabel, buttonLabel, buttonTip, choices,
  checkedValue, setContext, changedLine, failedLine,
} from '../../oracle/web/assets/ui/context.js';
import { set } from '../../oracle/web/assets/ui/store.js';

test('the button is only offered when the PC lists the feature', () => {
  assert.equal(contextSupported({ features: ['effort', 'context'] }), true);
  assert.equal(contextSupported({ features: ['effort'] }), false); // an older PC
  assert.equal(contextSupported({}), false);
  assert.equal(contextSupported(null), false);
});

test('sizes in short words', () => {
  assert.equal(shortSize(16384), '16K');
  assert.equal(shortSize(40960), '40K');
  assert.equal(shortSize(262144), '256K');
  assert.equal(shortSize(1048576), '1M');
  assert.equal(shortSize(1000), '1000');
  assert.equal(shortSize(0), '');
  assert.equal(shortSize(-1), '');
  assert.equal(shortSize('16384'), '');
  assert.equal(choiceLabel(AUTO), 'Auto');
  assert.equal(choiceLabel(MAX), 'Max');
  assert.equal(choiceLabel(32768), '32K');
});

test("the model's context facts", () => {
  const m = { id: 'q', name: 'Qwen', state: 'loaded', contextSize: 16384, contextSetting: 0, contextMax: 262144 };
  assert.deepEqual(modelContext(m), { id: 'q', name: 'Qwen', setting: 0, max: 262144, live: 16384, state: 'loaded' });
  // Not loaded: the last real size is not shown.
  assert.equal(modelContext({ ...m, state: 'unloaded' }).live, 0);
  // Nonsense from the PC is Auto.
  assert.equal(modelContext({ ...m, contextSetting: -7 }).setting, 0);
  assert.equal(modelContext({ ...m, contextSetting: -1 }).setting, -1);
  assert.deepEqual(modelContext(undefined), { id: '', name: '', setting: 0, max: 0, live: 0, state: '' });
});

test('what the button shows and says', () => {
  const loaded = modelContext({ id: 'q', state: 'loaded', contextSize: 16384, contextSetting: 0, contextMax: 131072 });
  assert.equal(buttonLabel(loaded), '16K');
  assert.equal(buttonTip(loaded), 'Context: Auto (16K now)');
  const chosen = modelContext({ id: 'q', state: 'unloaded', contextSetting: 32768, contextMax: 131072 });
  assert.equal(buttonLabel(chosen), '32K');
  assert.equal(buttonTip(chosen), 'Context: 32K');
  const max = modelContext({ id: 'q', state: 'unloaded', contextSetting: -1, contextMax: 131072 });
  assert.equal(buttonLabel(max), '128K');
  assert.equal(buttonTip(max), 'Context: Max (128K)');
  assert.equal(buttonLabel(modelContext({ id: 'q', state: 'unloaded' })), 'Auto');
});

test('the menu offers only what the model takes', () => {
  const rows = choices(modelContext({ id: 'q', contextMax: 40960 }));
  assert.deepEqual(rows.map((r) => r.value), [AUTO, 8192, 16384, 32768, MAX]);
  assert.equal(rows.at(-1).label, 'Max (40K)');
  // The maximum itself is "Max", not a second row.
  assert.deepEqual(choices(modelContext({ id: 'q', contextMax: 131072 })).map((r) => r.value),
    [AUTO, 8192, 16384, 32768, 65536, MAX]);
  // Not known: every size.
  assert.deepEqual(choices(modelContext({ id: 'q' })).map((r) => r.value), [AUTO, ...SIZES, MAX]);
  // An unusual size chosen in Settings stays listed.
  assert.ok(choices(modelContext({ id: 'q', contextSetting: 12000, contextMax: 131072 })).some((r) => r.value === 12000));
  for (const r of rows) assert.ok(r.label && r.help, 'every row has words');
});

test('the ticked row', () => {
  assert.equal(checkedValue(modelContext({ contextSetting: 0 })), AUTO);
  assert.equal(checkedValue(modelContext({ contextSetting: 32768, contextMax: 131072 })), 32768);
  assert.equal(checkedValue(modelContext({ contextSetting: 131072, contextMax: 131072 })), MAX);
  assert.equal(checkedValue(modelContext({ contextSetting: -1 })), MAX);
});

test('the toasts', () => {
  const loaded = modelContext({ id: 'q', name: 'Qwen', state: 'loaded' });
  assert.equal(changedLine(32768, loaded), 'Reloading Qwen with a context size of 32K…');
  assert.equal(changedLine(32768, loaded, 'After the reply.'), 'After the reply.');
  assert.match(changedLine(AUTO, modelContext({ id: 'q', name: 'Qwen', state: 'unloaded' })), /applies when Qwen loads/);
  assert.match(failedLine(loaded), /smaller size/);
  assert.match(T.footnote, /reloads the model/);
});

test('setContext calls the PC with the model and the size', async () => {
  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push([String(url), JSON.parse(opts.body)]);
    return new Response(JSON.stringify({ model: { id: 'q' }, notice: 'Later.' }), { status: 200, headers: { 'Content-Type': 'application/json' } });
  };
  set({ status: { features: ['context'], model: { id: 'q', state: 'loaded' } } });
  const res = await setContext(65536);
  assert.deepEqual(res, { ok: true, notice: 'Later.' });
  assert.equal(calls.length, 1);
  assert.match(calls[0][0], /\/api\/models\/context$/);
  assert.deepEqual(calls[0][1], { id: 'q', contextSize: 65536 });
  const errors = [];
  assert.deepEqual(await setContext(MAX, { model: {}, onError: (m) => errors.push(m) }), { ok: false, notice: '' });
  assert.deepEqual(errors, [T.noModel]);
});
