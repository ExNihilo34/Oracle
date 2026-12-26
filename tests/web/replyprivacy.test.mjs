// Covered keys in replies and the link check (Oracle 3.10).
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { coverReply, DOTS, doubt, outside } from '../../oracle/web/assets/ui/shownrequest.js';

const KEY = `sk-${'a1B2'.repeat(8)}`;

test('a finished reply covers keys and leaves the rest', () => {
  assert.deepEqual(coverReply('Nothing here.'), { text: 'Nothing here.', count: 0 });
  assert.deepEqual(coverReply(`Use ${KEY} now.`), { text: `Use ${DOTS} now.`, count: 1 });
  assert.equal(coverReply('password = "hunter2hunter2"').text, `password = "${DOTS}"`);
  assert.equal(coverReply('The token: required. Ask a risk-averse friend.').count, 0);
  assert.deepEqual(coverReply(undefined), { text: '', count: 0 });
});

test('while a reply is written no part of a key is ever drawn', () => {
  for (const [whole, secret] of [[`Your key is ${KEY} and more`, KEY], ['x\npassword: "hunter2hunter2" ok', 'hunter2hunter2'],
    [`Authorization: Bearer ${'ab12'.repeat(6)} ok`, 'ab12'.repeat(6)]]) {
    for (let i = 1; i <= whole.length; i++) {
      const { text } = coverReply(whole.slice(0, i), true);
      assert.ok(!text.includes(secret.slice(0, 5)), `${i}: ${text}`);
    }
    assert.ok(coverReply(whole, true).text.includes(DOTS));
  }
});

test('ordinary text is hardly held back, and long replies stay quick', () => {
  assert.equal(coverReply('Hello wor', true).text, 'Hello wor');
  assert.equal(coverReply('- one\n- two is', true).text, '- one\n- two is');
  const long = 'Some words about tokens and keys, and code = fine;\n'.repeat(4000);
  const t = performance.now();
  for (let i = 0; i < 5; i++) coverReply(long, true);
  const each = (performance.now() - t) / 5;
  console.log(`200 KB: ${each.toFixed(1)} ms`);
  assert.ok(each < 60);
});

test('only addresses outside Oracle are checked, and odd ones are named', () => {
  const here = 'http://127.0.0.1:8484';
  assert.equal(outside('http://127.0.0.1:8484/#/new', here), null);
  assert.equal(outside('mailto:a@b.c', here), null);
  assert.equal(outside('nonsense', here), null);
  assert.equal(outside('https://example.com/a', here).host, 'example.com');
  assert.equal(doubt(outside('https://example.com/', here)), '');
  for (const odd of ['https://bank.com@evil.example/', 'https://xn--pple-43d.com/', 'http://203.0.113.7/x', 'http://example.com/']) {
    assert.ok(doubt(outside(odd, here)), odd);
  }
});
