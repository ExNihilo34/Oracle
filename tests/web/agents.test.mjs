// ui/agentstate.js: the words of Settings → Agents (node --test tests/web/agents.test.mjs).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { AGENT_MODES, machineLine, modeOf, movedLine, withMode } from '../../oracle/web/assets/ui/agentstate.js';

const view = { agents: [{ id: 'aaaaaaaa' }], modes: { aaaaaaaa: 'any', bbbbbbbb: 'off' } };

test('each agent has its own choice, and one that is gone is forgotten', () => {
  assert.deepEqual(AGENT_MODES.map((m) => m.value), ['same', 'any', 'off']);
  assert.equal(modeOf(view, 'aaaaaaaa').value, 'any');
  assert.equal(modeOf(view, 'pc').value, 'same');
  assert.deepEqual(withMode(view, 'pc', 'off'), { aaaaaaaa: 'any', pc: 'off' });
  assert.deepEqual(withMode(view, 'aaaaaaaa', 'same'), {});
});

test('a machine says whether it could help', () => {
  const same = [{ name: 'Gemma', same: true }];
  assert.deepEqual(machineLine({ state: 'free', models: same }), { dot: 'ok', text: 'Free · Gemma' });
  assert.equal(machineLine({ state: 'busy', models: [{ name: 'Qwen', same: false }] }).text, 'Busy · Qwen (not the model loaded here)');
  assert.match(machineLine({ state: 'free', models: [] }).text, /load one there/);
  assert.equal(machineLine({ state: 'away', models: [] }).dot, 'err');
  assert.equal(machineLine({ state: 'down', models: [] }, { here: true }).dot, 'err');
  assert.equal(machineLine({ state: 'free', models: [] }, { here: true }).text, 'No model loaded');
});

test('a request that moved says where, why and with which model', () => {
  const e = { agent: 'Newsletter', machine: 'Mac mini', model: 'Gemma', same: true, why: 'busy', state: 'done' };
  assert.deepEqual(movedLine(e, 'just now'), { title: 'Newsletter → Mac mini', text: 'Answered with Gemma, because this machine was busy · just now', failed: false });
  assert.match(movedLine({ ...e, same: false, why: 'down', state: 'failed' }, 'x').text, /^Not finished with Gemma \(a different model\), because llama.cpp here didn’t answer/);
});
