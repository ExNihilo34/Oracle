// The DOM-free parts of what came from the native Windows app (Oracle 3.10).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { looksLikeText, canGoIntoMessage, decodeText, asMessage, withFiles, readFiles, MAX_FILES, MAX_FILE_BYTES } from '../../oracle/web/assets/ui/textfile.js';
import { outdated, savePictures, loadPictures, MAX_PLACES } from '../../oracle/web/assets/ui/draftpics.js';
import { MAX_DRAFT_AGE_MS } from '../../oracle/web/assets/ui/drafts.js';

const file = (name, text, type = '') => ({ name, type, size: text.length, arrayBuffer: async () => new TextEncoder().encode(text).buffer });

test('text files are told by name or kind', () => {
  assert.ok(looksLikeText({ name: 'a.PY' }) && looksLikeText({ name: 'README', type: 'text/plain' }));
  assert.ok(!looksLikeText({ name: 'a.pdf', type: 'application/pdf' }) && !looksLikeText({ name: 'py' }) && !looksLikeText(null));
  assert.equal(canGoIntoMessage([file('a.txt', 'x'), file('b.pdf', 'x')]), false);
  assert.equal(canGoIntoMessage([]), false);
  assert.equal(canGoIntoMessage(Array.from({ length: MAX_FILES + 1 }, () => file('a.txt', 'x'))), false);
  assert.equal(canGoIntoMessage([{ name: 'a.txt', size: MAX_FILE_BYTES + 1 }]), false);
});

test('their text goes after what is typed, between fences it cannot close', async () => {
  assert.equal(asMessage('a.txt', 'hi\n'), 'a.txt:\n```\nhi\n```');
  assert.equal(asMessage('a`\n.md', '```js\nx\n```'), 'a  .md:\n````\n```js\nx\n```\n````');
  assert.equal(withFiles('Look:  ', await readFiles([file('a.txt', 'one\r\ntwo')])), 'Look:\n\na.txt:\n```\none\ntwo\n```\n\n');
  assert.equal(withFiles('', ['x']), 'x\n\n');
});

test('what is not text is refused', () => {
  assert.throws(() => decodeText(new Uint8Array([0x50, 0x4b, 0, 1]), 'a.txt'), /a\.txt/);
  assert.throws(() => decodeText(new Uint8Array([0xc3, 0x28])), /text file/);
  assert.equal(decodeText(new Uint8Array([0xff, 0xfe, 0x68, 0, 0x69, 0])), 'hi');
});

test('old draft pictures go; without IndexedDB nothing breaks', async () => {
  const now = Date.now();
  const rows = Array.from({ length: MAX_PLACES + 2 }, (_, i) => ({ key: `k${i}`, at: now - i }));
  assert.deepEqual(outdated(rows, now), [`k${MAX_PLACES}`, `k${MAX_PLACES + 1}`]);
  assert.deepEqual(outdated([{ key: 'old', at: now - MAX_DRAFT_AGE_MS - 1 }], now), ['old']);
  await savePictures('chat:a', ['data:x']);
  assert.deepEqual(await loadPictures('chat:a'), []);
});
