// ui/monitorstate.js: what the Monitor panel shows (node --test tests/web/monitor.test.mjs).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { monitorSupported, gb, machineRows, modelLine, machineProblem, History, sparkPaths, HISTORY } from '../../oracle/web/assets/ui/monitorstate.js';

const GB = 1024 ** 3;

test('only an Oracle that has it shows the monitor', () => {
  assert.equal(monitorSupported({ features: ['tools', 'monitor'] }), true);
  assert.equal(monitorSupported({ features: ['tools'] }), false);
  assert.equal(monitorSupported(null), false);
  assert.equal(gb(14.5 * GB), '14.5 GB');
  assert.equal(gb(128 * GB), '128 GB');
});

test('rows: memory, processor and each card with what is known of it', () => {
  const rows = machineRows({
    ram: { totalBytes: 32 * GB, usedBytes: 30 * GB },
    cpu: { percent: 18.4 },
    gpus: [{ name: 'RTX 4070', vendor: 'nvidia', totalBytes: 12 * GB, usedBytes: 9 * GB, percent: 35 },
      { name: 'Radeon', vendor: 'amd', totalBytes: 8 * GB, usedBytes: null, percent: null }],
  });
  assert.deepEqual(rows.map((r) => r.key), ['ram', 'cpu', 'gpu0', 'gpu1']);
  assert.equal(rows[0].text, '30.0 GB of 32.0 GB');
  assert.equal(rows[0].warn, true); // (over 90%)
  assert.equal(rows[1].text, '18%');
  assert.equal(rows[2].text, '9.0 GB of 12.0 GB · 35% busy');
  assert.equal(rows[2].fraction, 0.35);
  assert.equal(rows[3].fraction, null);
  assert.match(rows[3].text, /No live reading/);
  // A Mac: one GPU, sharing the memory; a processor reading not there yet (the first one).
  const mac = machineRows({ ram: { totalBytes: 64 * GB, usedBytes: 40 * GB }, cpu: { percent: null },
    gpus: [{ vendor: 'apple', shared: true, totalBytes: 56 * GB, usedBytes: 38 * GB, percent: 80 }] });
  assert.deepEqual(mac.map((r) => r.label), ['Memory', 'GPU']);
});

test('what the models are doing, in one line', () => {
  const loaded = [{ id: 'g', name: 'Gemma 4 12B', state: 'loaded' }];
  assert.deepEqual(modelLine({ models: { loaded, replies: [{ name: 'Qwen 4 · Mac mini', phase: 'writing', tokensPerSecond: 41.3 }] } }),
    { busy: true, text: 'Writing a reply · 41 tokens/s', detail: 'Qwen 4 · Mac mini' });
  assert.equal(modelLine({ models: { replies: [{ name: 'Q', phase: 'reading' }] } }).text, 'Reading the message');
  assert.equal(modelLine({ models: { loaded, forOthers: 1 } }).text, 'Answering for another machine');
  assert.equal(modelLine({ models: { loaded: [{ name: 'Q', state: 'loading', progress: 0.42 }] } }).text, 'Loading · 42%');
  assert.deepEqual(modelLine({ models: { loaded, last: { tokensPerSecond: 7.25 } } }),
    { busy: false, text: 'Idle · last reply 7.3 tokens/s', detail: 'Gemma 4 12B' });
  assert.equal(modelLine({ models: { lentTo: ['Gaming PC'] } }).text, 'Lending its memory to Gaming PC');
  assert.equal(modelLine({ models: {} }).text, 'No model loaded');
  assert.equal(machineProblem({ state: 'old', text: 'Update Oracle on Mac mini to see it here.' }).dot, 'warn');
  assert.equal(machineProblem({ state: 'offline' }).dot, 'err');
});

test('graphs keep two minutes and fill in from the right', () => {
  const hist = new History(3);
  for (const v of [0.1, 0.2, 2, -1]) hist.push('a', v);
  assert.deepEqual(hist.get('a'), [0.2, 1, 0]);
  hist.push('b', 0.5);
  hist.keepOnly(new Set(['b']));
  assert.deepEqual(hist.get('a'), []);
  assert.equal(HISTORY, 60);
  const one = sparkPaths([0.5], 100, 18, 3);
  assert.match(one.line, /^M100\.0 9\.0L100\.0 9\.0$/);
  const gap = sparkPaths([0, null, 1], 100, 18, 3);
  assert.equal(gap.line.split('M').length - 1, 2); // (a missing reading breaks the line)
  assert.match(sparkPaths([0, 1], 100, 18, 3).line, /^M50\.0 17\.0L100\.0 1\.0$/);
});
