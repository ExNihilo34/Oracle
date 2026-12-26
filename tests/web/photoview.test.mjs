// The photo viewer's rules (oracle/web/assets/ui/photostate.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import { photosOf, photoName, isImage, needsHelp, ACCEPT } from '../../oracle/web/assets/ui/photostate.js';

test('only pictures inside the message are shown, never an address', () => {
  const ok = 'data:image/png;base64,AAAA';
  assert.deepEqual(photosOf([ok, 'https://example.com/a.png', 'data:text/html,<b>', null, 7]), [ok]);
  assert.deepEqual(photosOf(undefined), []);
});

test('a saved photo gets the ending of its type', () => {
  assert.equal(photoName('data:image/jpeg;base64,AAAA', 1), 'Oracle photo 1.jpg');
  assert.equal(photoName('data:image/gif;base64,AAAA', 2), 'Oracle photo 2.gif');
  assert.equal(photoName('', 3), 'Oracle photo 3.png');
});

test('an iPhone photo counts as a picture, also when Windows gives it no type', () => {
  for (const f of [{ name: 'IMG_1.HEIC', type: '' }, { name: 'a.heif', type: 'image/heif' }, { name: 'scan.tif', type: 'image/tiff' }]) {
    assert.equal(isImage(f), true, f.name);
    assert.equal(needsHelp(f), true, f.name);
  }
  assert.equal(needsHelp({ name: 'a.png', type: 'image/png' }), false);
  assert.equal(isImage({ name: 'a.png', type: 'image/png' }), true);
  assert.equal(isImage({ name: 'notes.txt', type: 'text/plain' }), false);
  assert.equal(isImage({ name: 'heic.txt', type: '' }), false);
  assert.equal(isImage(null), false);
  for (const end of ['image/heic', '.heic', '.heif']) assert.ok(ACCEPT.split(',').includes(end));
});
