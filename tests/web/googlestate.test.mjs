// Unit tests for oracle/web/assets/ui/googlestate.js: what Settings → Tools says about the Google
// account and the Google Maps key (Oracle 3.6), and the words of the Google steps.
//   node --test tests/web/*.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { googleSupported, PRODUCTS, LINKS, T, stage, accountView, productText, usageLine, pageUrl } from '../../oracle/web/assets/ui/googlestate.js';
import { PC_ONLY_SETTINGS } from '../../oracle/web/assets/ui/access.js';
import { summaryText, stepIcon, ONCE_ANSWERS } from '../../oracle/web/assets/ui/steps.js';
import { icon } from '../../oracle/web/assets/icons.js';

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8');
const IN = { client: true, signedIn: true, email: 'alex@example.com', waiting: false, problem: '', allowed: { mail: true, calendar: true, drive: false } };

test('googleSupported: only a PC that lists "google"', () => {
  assert.equal(googleSupported({ features: ['live', 'google'] }), true);
  for (const odd of [{ features: ['live'] }, { features: 'google' }, {}, null]) assert.equal(googleSupported(odd), false);
});

test('every product has its setting, which only the PC may change', () => {
  const config = read('oracle/config.py');
  for (const p of PRODUCTS) {
    assert.ok(config.includes(`"${p.setting}": True`), p.setting);
    assert.ok(PC_ONLY_SETTINGS.includes(p.setting), p.setting);
  }
  assert.ok(read('docs/GOOGLE.md').length > 1000 && LINKS.guide.endsWith('/docs/GOOGLE.md'));
});

test('stage and accountView: one line for every state', () => {
  assert.equal(stage(null), 'none');
  assert.equal(stage({ client: true }), 'client');
  assert.equal(stage({ ...IN, waiting: true }), 'waiting');
  assert.equal(stage(IN), 'in');
  assert.deepEqual(accountView({}), { text: T.setup, dot: '' });
  assert.deepEqual(accountView({ client: true }), { text: T.ready, dot: '' });
  assert.deepEqual(accountView({ client: true, waiting: true, problem: 'old' }), { text: T.waiting, dot: 'pulse' });
  assert.deepEqual(accountView({ client: true, problem: 'It ended.' }), { text: 'It ended.', dot: 'warn' });
  assert.deepEqual(accountView(IN), { text: 'Signed in as alex@example.com', dot: 'ok' });
});

test('productText says when Google’s page did not allow a product', () => {
  const [mail, , drive] = PRODUCTS;
  assert.equal(productText(IN, mail), mail.desc);
  assert.equal(productText(IN, drive), T.notAllowed);
  assert.equal(productText({}, drive), drive.desc);
});

test('usageLine and pageUrl', () => {
  const st = { mapsKey: true, mapsUsage: { places: { used: 12, limit: 900 }, routes: { used: 3, limit: 4500 } } };
  assert.equal(usageLine(st), 'This month: 12 of 900 place searches, 3 of 4,500 routes.');
  assert.equal(usageLine({ ...st, mapsKey: false }), '');
  assert.equal(usageLine({ mapsKey: true }), '');
  assert.equal(pageUrl('https://accounts.google.com/o/x'), 'https://accounts.google.com/o/x');
  for (const odd of ['https://accounts.google.com.example.org/', 'javascript:alert(1)', null]) assert.equal(pageUrl(odd), '');
});

test('the Google steps: icons, and the same words as the PC', () => {
  for (const kind of ['mail', 'calendar', 'drive']) assert.ok(icon(stepIcon(kind)).length > 60, kind);
  const python = read('oracle/tools/prompt.py');
  const names = [...read('oracle/tools/google.py').matchAll(/^ {8}name="(\w+)"/gm)].map((m) => m[1]);
  assert.equal(names.length, 10);
  for (const tool of names) {
    const words = summaryText([{ id: 's1', tool, kind: 'mail', status: 'done' }]);
    assert.ok(words && python.includes(`("${tool}", "${words}")`), `${tool}: ${words}`);
  }
  assert.deepEqual(ONCE_ANSWERS.map((a) => a.answer), ['allow', 'deny']);
});
