// ui/clusterstate.js: the Monitor's Jobs and Shared folder parts (node --test tests/web/cluster.test.mjs).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { ago, jobLines, sharedLine, SHARE_WORK } from '../../oracle/web/assets/ui/clusterstate.js';

const GB = 1024 ** 3;

test('times read like a person would say them', () => {
  assert.equal(ago(12), '12 s');
  assert.equal(ago(180), '3 min');
  assert.equal(ago(3900), '1 h 5 min');
  assert.equal(ago(7200), '2 h');
  assert.equal(ago(-3), '0 s');
});

test('jobs: what is being written, where, and a reply that moved to a free machine', () => {
  const v = jobLines({
    shareWork: 'same',
    jobs: [
      { chatId: 'a', title: 'Trip plan', model: 'q@m', modelName: 'Qwen 4 35B · Mac mini', machine: 'Mac mini', state: 'writing', seconds: 12, council: false, routedFrom: '' },
      { chatId: 'b', title: '', model: 'g', modelName: 'Gemma 4 12B', machine: 'Gaming PC', state: 'writing', seconds: 75, council: false, routedFrom: 'g@m', routedFromMachine: 'Mac mini' },
      { chatId: 'c', title: 'Council', model: '', modelName: '', machine: '', state: 'waiting', seconds: 3, council: true, routedFrom: '' },
    ],
  });
  assert.equal(v.lines[0].title, 'Trip plan');
  assert.equal(v.lines[0].text, 'Writing · Qwen 4 35B on Mac mini · 12 s');
  assert.equal(v.lines[0].busy, true);
  assert.equal(v.lines[1].title, 'Untitled chat');
  assert.equal(v.lines[1].text, 'Writing · Gemma 4 12B on Gaming PC · 1 min (moved here: Mac mini was busy)');
  assert.equal(v.lines[2].text, 'The council is working · 3 s');
  assert.equal(v.lines[2].busy, false);
  assert.equal(v.empty, '');
  assert.equal(v.mode, 'Share the work: same model only');
  const none = jobLines({ jobs: [], shareWork: 'off' });
  assert.equal(none.empty, 'No replies are being written right now.');
  assert.equal(none.mode, 'Share the work: off');
  assert.deepEqual(SHARE_WORK.map((x) => x.value), ['off', 'same', 'any']);
});

test('the shared folder on the home, on a machine that copies it, and off', () => {
  assert.deepEqual(sharedLine({ on: false }), { dot: '', text: 'Shared folder: off', detail: 'Switch it on in Settings → Machines.' });
  const home = sharedLine({ on: true, role: 'home', files: 3, bytes: 1.5 * GB, copiedBy: [{ name: 'Gaming PC (Oracle)', seconds: 5 }] });
  assert.equal(home.text, 'Shared folder: 3 files · 1.5 GB');
  assert.equal(home.detail, 'Kept here; copied on Gaming PC (Oracle)');
  assert.equal(home.dot, 'ok');
  assert.match(sharedLine({ on: true, role: 'home', files: 0, copiedBy: [] }).detail, /no other machine/);
  assert.equal(sharedLine({ on: true, role: 'home', missing: true, path: '/x' }).dot, 'err');
  const copy = sharedLine({ on: true, role: 'copy', mirror: { state: 'ok', files: 1, text: 'In step with Mac mini.' } });
  assert.deepEqual(copy, { dot: 'ok', text: 'Shared folder: 1 file in step', detail: 'In step with Mac mini.' });
  assert.equal(sharedLine({ on: true, role: 'copy', mirror: { state: 'offline', text: 'Mac mini can’t be reached' } }).dot, 'err');
  assert.equal(sharedLine({ on: true, role: 'copy', mirror: { state: 'homeoff', text: '…' } }).dot, 'warn');
});
