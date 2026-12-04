// Tests for oracle/web/sw.js: the app shell it keeps for offline starts.
//   node --test tests/web/*.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const WEB = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'oracle', 'web');
const SW = readFileSync(join(WEB, 'sw.js'), 'utf8');

function shellList() {
  const m = SW.match(/const SHELL = \[([\s\S]*?)\];/);
  assert.ok(m, 'sw.js has no SHELL list');
  return [...m[1].matchAll(/'([^']+)'/g)].map((x) => x[1]);
}

function filesUnder(dir) {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    return statSync(p).isDirectory() ? filesUnder(p) : [p];
  });
}

test('every script and style sheet of the app is kept for offline starts', () => {
  // A module left out isn't there offline, so the import fails and the app never starts: the
  // page stays on its loading skeleton with no message.
  const shell = new Set(shellList());
  const assets = filesUnder(join(WEB, 'assets'))
    .filter((p) => /\.(js|css)$/.test(p))
    .map((p) => `/${relative(WEB, p).split(sep).join('/')}`);
  assert.ok(assets.includes('/assets/ui/access.js') && assets.includes('/assets/app.js'));
  const missing = assets.filter((a) => !shell.has(a));
  assert.deepEqual(missing, [], `add these to SHELL in oracle/web/sw.js (and bump CACHE): ${missing.join(', ')}`);
});

test('every file in the shell exists, so installing the cache never fails', () => {
  // cache.addAll() is all or nothing: one missing file and nothing is kept at all.
  const shell = shellList();
  assert.equal(new Set(shell).size, shell.length, 'a file is listed twice');
  for (const path of shell) {
    const file = path === '/' ? 'index.html' : path.slice(1);
    assert.ok(statSync(join(WEB, ...file.split('/')), { throwIfNoEntry: false })?.isFile(), `${path} doesn't exist`);
  }
});
