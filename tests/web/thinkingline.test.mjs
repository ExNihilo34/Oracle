// Unit tests for oracle/web/assets/ui/thinkingline.js. The iPhone app and the Windows app test the
// same values (ThinkingLineTests.swift, ThinkingLineTests.cs).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { WORDS, seedOf, wordAt, wordShown, timeShown, startOf } from '../../oracle/web/assets/ui/thinkingline.js';

test('the words start with Thinking and then follow an order of the reply’s own', () => {
  assert.equal(seedOf('m0000001'), 446);
  assert.equal(seedOf(''), 0);
  assert.equal(wordAt(446, 0), 'Thinking');
  assert.equal(wordAt(446, 3999), 'Thinking');
  assert.deepEqual([4000, 8000, 12000, 16000].map((ms) => wordAt(446, ms)),
    ['Looking closer', 'Pondering', 'Weighing it up', 'Decoding']);
});

test('every word comes up before one comes back', () => {
  const seen = new Set(Array.from({ length: WORDS.length - 1 }, (_, i) => wordAt(7, 4000 * (i + 1))));
  assert.equal(seen.size, WORDS.length - 1);
  assert.ok(!seen.has('Thinking'));
});

test('a new word is written letter by letter, the first one is there at once', () => {
  assert.equal(wordShown(446, 0), 'Thinking…');
  assert.equal(wordShown(446, 4000), 'L');
  assert.equal(wordShown(446, 4035), 'Lo');
  assert.equal(wordShown(446, 5000), 'Looking closer…');
  assert.equal(wordShown(446, 5000, true), 'Thinking…');
});

test('the time', () => {
  assert.deepEqual([0, 2999, 3000, 59999, 60000, 65000, 3720000, NaN].map(timeShown),
    ['', '', '3 s', '59 s', '1 m 0 s', '1 m 5 s', '1 h 2 m', '']);
});

test('counts from when the reply was made, unless a clock is off', () => {
  const now = Date.parse('2026-12-25T10:00:00Z');
  assert.equal(startOf('2026-12-25T09:59:50Z', now), now - 10000);
  for (const odd of ['2026-12-25T10:00:05Z', '2026-12-01T10:00:00Z', '', null, 'x']) assert.equal(startOf(odd, now), now);
});
