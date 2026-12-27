// Unit tests for oracle/web/assets/ui/reachstate.js (Oracle 3.3, working on your other machines):
// which machines the "+" menu offers a screen of, why a row can't be switched on, the chat's own
// machine, and the answers a step of a run on another machine's screen shows.   node --test tests/web/
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  T, SCREEN_ANSWERS, PAUSE_ANSWERS, hasReach, reachMachines, remoteScreen, screenBlocked, isRemoteStep, remoteAnswers, commandMachines, noCommands,
} from '../../oracle/web/assets/ui/reachstate.js';
import { shotUrl } from '../../oracle/web/assets/ui/screenstate.js';
import { activeLabel, FOLDER_WAITING, SCREEN_WAITING } from '../../oracle/web/assets/ui/steps.js';
import { state } from '../../oracle/web/assets/ui/store.js';

const PC = 'badc0de0123456789abcdef012345678';
const AIR = 'a1b2c3d4e5f60718293a4b5c6d7e8f90';
const machine = (over = {}) => ({ id: PC, name: 'Gaming PC', online: true, shares: true, folders: 1, screen: true, screenWhy: '', ...over });
const status = (machines = [machine()], screens = {}) => ({ features: ['tools', 'reach'], reach: { machines, screens, running: {} } });
const PHONE = { authenticated: true, local: false, device: { id: 'd3v1ce00', name: "Alex's iPhone" } };

test('an Oracle from before 3.3 has none of it', () => {
  const old = { features: ['tools', 'screen'], reach: { machines: [machine()], screens: { c0ffee01: PC } } };
  assert.equal(hasReach(old), false);
  assert.deepEqual(reachMachines(old), []);
  assert.equal(remoteScreen({ id: 'c0ffee01' }, old), null);
  assert.equal(hasReach({}), false);
  assert.equal(hasReach(null), false);
});

test('the machines are the ones the status lists, well formed', () => {
  const st = status([machine(), null, { id: 5, name: 'x' }, { id: AIR }, machine({ id: AIR, name: 'MacBook Air', online: false })]);
  assert.deepEqual(reachMachines(st).map((m) => m.name), ['Gaming PC', 'MacBook Air']);
  assert.deepEqual(reachMachines({ features: ['reach'] }), []);
  assert.deepEqual(reachMachines({ features: ['reach'], reach: { machines: 'no' } }), []);
});

test('the chat is switched on for the machine the status names', () => {
  const st = status([machine()], { c0ffee01: PC, deadbeef: AIR });
  assert.deepEqual(remoteScreen({ id: 'c0ffee01' }, st), { id: PC, name: 'Gaming PC' });
  assert.deepEqual(remoteScreen({ id: 'deadbeef' }, st), { id: AIR, name: 'another machine' }); // (not paired any more)
  assert.equal(remoteScreen({ id: 'other000' }, st), null);
  assert.equal(remoteScreen({ id: 'c0ffee01', _draft: true }, st), null);
  assert.equal(remoteScreen(null, st), null);
  assert.equal(remoteScreen({ id: 'c0ffee01' }, status([machine()], null)), null);
});

test('why a screen row cannot be switched on', () => {
  assert.equal(screenBlocked(machine()), null);
  assert.deepEqual(screenBlocked(machine(), { localScreen: true }), { text: T.withLocal });
  assert.deepEqual(screenBlocked(machine(), { draft: true }), { text: T.draft });
  assert.deepEqual(screenBlocked(machine({ online: false })), { text: 'Gaming PC doesn’t answer right now.' });
  assert.match(screenBlocked(machine({ screen: false })).text, /^Not switched on there yet: on Gaming PC, open Settings → Machines/);
  assert.deepEqual(screenBlocked(machine({ screenWhy: 'the screen is locked' })),
    { text: 'Gaming PC can’t be used right now: the screen is locked.' });
});

test('a step of a run on another machine is answered in the chat', () => {
  const step = { id: 's2', kind: 'screen', status: 'waiting', remote: 'Gaming PC', askId: 'ab12', askKind: 'screen', ask: 'Click “Save”?' };
  assert.equal(isRemoteStep(step), true);
  assert.equal(remoteAnswers(step), SCREEN_ANSWERS);
  assert.deepEqual(SCREEN_ANSWERS.map((a) => [a.answer, a.label]), [['allow', 'Allow'], ['deny', 'Skip']]);
  assert.equal(remoteAnswers({ ...step, askKind: 'pause' }), PAUSE_ANSWERS);
  assert.deepEqual(PAUSE_ANSWERS.map((a) => [a.answer, a.label]), [['allow', 'Continue'], ['deny', 'Stop']]);
  assert.equal(remoteAnswers({ ...step, status: 'done' }), null);
  assert.equal(remoteAnswers({ ...step, askId: '' }), null);
  // A run on this PC's own screen, asked for at the PC, is answered on its bar: no buttons in the chat. Asked for
  // from a phone, it names its question, and the chat has them.
  const away = { ...step, remote: undefined };
  assert.equal(remoteAnswers(away), SCREEN_ANSWERS);
  assert.equal(activeLabel(away), FOLDER_WAITING);
  const local = { ...away, askId: undefined };
  assert.equal(isRemoteStep(local), false);
  assert.equal(remoteAnswers(local), null);
  assert.equal(isRemoteStep({ ...step, kind: 'folder' }), false);
  assert.equal(isRemoteStep(null), false);
  // The work row says where to answer.
  assert.equal(activeLabel(step), FOLDER_WAITING);
  assert.equal(activeLabel({ ...step, askId: '' }), 'Answer here, or on the bar at the bottom of Gaming PC’s screen.');
  assert.equal(activeLabel(local), SCREEN_WAITING);
});

test('the pictures of a run on another machine are shown on every device', () => {
  state.auth = PHONE;
  const step = { id: 's1', kind: 'screen', shot: '1e96dcd06a9d/3' };
  assert.equal(shotUrl('c0ffee01', step), null);
  assert.equal(shotUrl('c0ffee01', { ...step, remote: 'Gaming PC' }), '/api/chats/c0ffee01/shots/1e96dcd06a9d/3.jpg');
  assert.equal(shotUrl('c0ffee01', { ...step, remote: 'Gaming PC', shot: '../x/1' }), null);
  assert.equal(shotUrl('c0ffee01', { ...step, remote: '' }), null);
  state.auth = { authenticated: true, local: true };
  assert.equal(shotUrl('c0ffee01', step), '/api/chats/c0ffee01/shots/1e96dcd06a9d/3.jpg');
});

test('which computer runs the commands of a chat, and why none does (3.12)', () => {
  const st = status([machine({ commands: true }), machine({ id: AIR, name: 'MacBook Air', commands: false, commandsAway: true, online: false }), machine({ id: 'x', commands: false })]);
  assert.deepEqual(commandMachines(st).map((m) => [m.name, m.away]), [['Gaming PC', false], ['MacBook Air', true]]);
  assert.match(T.commandsAway('Gaming PC'), /^Gaming PC is off, asleep or not connected/);
  assert.equal(noCommands(st), '');
  assert.equal(noCommands({ ...st, reach: { ...st.reach, noCommands: 'It is off on Mac mini' } }), 'It is off on Mac mini');
  assert.equal(noCommands({ features: [], reach: { noCommands: 'x' } }), '');
});
