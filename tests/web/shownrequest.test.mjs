// What a waiting request shows (ui/shownrequest.js). The keys here are made up.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { COVERED, LONGEST_HIDDEN_RUN, secretValues, writeOut, shownRequest, shownLine } from '../../oracle/web/assets/ui/shownrequest.js';

const KEY = `sk-${'a1b2c3d4'.repeat(4)}`;
const u = (...codes) => String.fromCodePoint(...codes);

test('an ordinary request is shown as it is', () => {
  for (const raw of ['ls -la', 'git commit -m "password: required"', 'task-runner --all', 'x = token(1)', 'echo "Grüße 👩‍💻 ❤️"\n\tdone\r\n']) {
    const r = shownRequest(raw);
    assert.equal(r.text, raw);
    assert.deepEqual([r.whole, r.mustShow, r.blocked, r.notes], ['', false, '', []], raw);
  }
  assert.equal(shownRequest('a\nb\nc\n').lines, 3);
  assert.equal(shownRequest('').lines, 0);
});

test('keys and passwords are covered, and the whole text is still there', () => {
  for (const raw of [`curl -H "Authorization: Bearer ${KEY}" x`, `export KEY=${KEY}`, 'password=hunter2hunter2 run', '{"api_key": "abc123def456"}']) {
    const r = shownRequest(raw);
    assert.ok(r.text.includes(COVERED), raw);
    assert.equal(r.whole, raw);
    assert.equal(r.notes.length >= 1, true);
    assert.ok(!r.text.includes(KEY) && !r.text.includes('hunter2') && !r.text.includes('abc123def456'), raw);
  }
  assert.equal(secretValues(`a ${KEY} b ${KEY}`).length, 2);
});

test('a covered part that could be a command must be shown before it can be allowed', () => {
  assert.equal(shownRequest(`export KEY=${KEY}`).mustShow, false);
  assert.equal(shownRequest('password="x1; rm -rf ~/things"').mustShow, true);
});

test('characters nobody sees are written out; too many in a row are refused', () => {
  const r = shownRequest(`rm a${u(0x202e)}txt`);
  assert.equal(r.text, 'rm a⟦U+202E⟧txt');
  assert.equal(r.blocked, '');
  assert.equal(r.notes.length, 1);
  assert.equal(shownRequest('x' + u(0x200b).repeat(LONGEST_HIDDEN_RUN)).blocked, '');
  assert.notEqual(shownRequest('x' + u(0xe0041).repeat(LONGEST_HIDDEN_RUN + 1)).blocked, '');
  assert.equal(writeOut(`a${u(0x200d)}b`).marked, 1); // (a joiner is only fine inside an emoji)
  assert.equal(shownLine(`run ${u(0x2066)}x`), 'run ⟦U+2066⟧x');
});
