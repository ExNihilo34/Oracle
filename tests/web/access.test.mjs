// Unit tests for oracle/web/assets/ui/access.js (what the PC and paired devices may do).
//   node --test tests/web/
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  PC_ONLY_SETTINGS, PC_ONLY_NOTE, onPC, canManageDevice, reachableFromOtherDevices, apiBaseUrls, setupDoneElsewhere,
} from '../../oracle/web/assets/ui/access.js';

test('onPC: only an answer that says local is the PC', () => {
  assert.equal(onPC({ authenticated: true, local: true }), true);
  assert.equal(onPC({ authenticated: true, local: false, device: { id: 'a' } }), false);
  // Unknown counts as another device, so PC-only controls stay hidden.
  assert.equal(onPC(null), false);
  assert.equal(onPC(undefined), false);
  assert.equal(onPC({ authenticated: true }), false);
  assert.equal(onPC({ local: 'true' }), false);
});

test('canManageDevice: the PC manages every device, a paired device only itself', () => {
  const pc = { authenticated: true, local: true };
  const phone = { authenticated: true, local: false, device: { id: 'me' } };
  const me = { id: 'me', current: true };
  const other = { id: 'other', current: false };
  assert.equal(canManageDevice(pc, me), true);
  assert.equal(canManageDevice(pc, other), true);
  assert.equal(canManageDevice(pc, { id: 'key', kind: 'api' }), true);
  assert.equal(canManageDevice(phone, me), true);
  assert.equal(canManageDevice(phone, other), false);
  assert.equal(canManageDevice(phone, { id: 'x' }), false);
  assert.equal(canManageDevice(phone, null), false);
});

test('PC-only settings match the gateway', () => {
  assert.deepEqual([...PC_ONLY_SETTINGS].sort(), ['engineBackend', 'enginePath', 'remoteMode', 'requireLoginOnPC', 'startAtLogin']);
  assert.ok(Object.isFrozen(PC_ONLY_SETTINGS));
  assert.equal(PC_ONLY_NOTE, 'You can change this on the PC running Oracle.');
});

test('reachableFromOtherDevices: loopback and non-http addresses are PC-only', () => {
  assert.equal(reachableFromOtherDevices('https://jake-pc.tail1234.ts.net'), true);
  assert.equal(reachableFromOtherDevices('http://192.168.1.20:8484'), true);
  assert.equal(reachableFromOtherDevices('http://127.0.0.1:8484'), false);
  assert.equal(reachableFromOtherDevices('http://localhost:8484/'), false);
  assert.equal(reachableFromOtherDevices('http://[::1]:8484/'), false);
  assert.equal(reachableFromOtherDevices('ftp://jake-pc'), false);
  assert.equal(reachableFromOtherDevices('not a url'), false);
  assert.equal(reachableFromOtherDevices(''), false);
});

test('apiBaseUrls: this PC, plus the remote address only while remote access is on', () => {
  const origin = 'http://127.0.0.1:8484';
  assert.deepEqual(apiBaseUrls(origin, { mode: 'off', state: 'off' }), [
    { id: 'pc', label: 'On this PC', url: 'http://127.0.0.1:8484/v1' },
  ]);
  assert.deepEqual(apiBaseUrls(origin, { mode: 'tailscale', state: 'on', url: 'https://jake-pc.tail1234.ts.net' }), [
    { id: 'pc', label: 'On this PC', url: 'http://127.0.0.1:8484/v1' },
    { id: 'remote', label: 'From your other devices', url: 'https://jake-pc.tail1234.ts.net/v1' },
  ]);
  assert.deepEqual(apiBaseUrls(origin, { mode: 'lan', state: 'on', url: 'http://192.168.1.20:8484/' }).map((u) => [u.label, u.url]), [
    ['On this PC', 'http://127.0.0.1:8484/v1'],
    ['From your home network', 'http://192.168.1.20:8484/v1'],
  ]);
  // Not yet working, or an address only the PC can open: no second line.
  assert.equal(apiBaseUrls(origin, { mode: 'tailscale', state: 'needs-login', url: 'https://jake-pc.tail1234.ts.net' }).length, 1);
  assert.equal(apiBaseUrls(origin, { mode: 'lan', state: 'on', url: 'http://localhost:8484' }).length, 1);
  assert.equal(apiBaseUrls(origin, { mode: 'lan', state: 'on', url: 'javascript:alert(1)' }).length, 1);
  assert.equal(apiBaseUrls(origin, null).length, 1);
  assert.equal(apiBaseUrls(origin, undefined).length, 1);
  // A trailing slash or path is kept tidy.
  assert.equal(apiBaseUrls('http://localhost:8484/', null)[0].url, 'http://localhost:8484/v1');
  assert.equal(apiBaseUrls('null', null).length, 0);
});

test('setupDoneElsewhere: close setup only when the server says it is done and this page did not do it', () => {
  assert.equal(setupDoneElsewhere({ firstRun: false }), true);
  assert.equal(setupDoneElsewhere({ firstRun: false }, { ownAction: false }), true);
  assert.equal(setupDoneElsewhere({ firstRun: false }, { ownAction: true }), false);
  assert.equal(setupDoneElsewhere({ firstRun: true }), false);
  assert.equal(setupDoneElsewhere({}), false); // no answer yet is not "done"
  assert.equal(setupDoneElsewhere(null), false);
});
