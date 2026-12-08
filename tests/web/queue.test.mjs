// Tests for oracle/web/assets/ui/queuestate.js: the words and helpers of the message queue.
//   node --test tests/web/*.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { T, queueLabel, previewOf, queueOf, canQueue, queueKey, ownQueueWait, streamQueueNews, CATCH_UP_MS } from '../../oracle/web/assets/ui/queuestate.js';

test('the line above the waiting messages says when they go out', () => {
  assert.equal(queueLabel(1, true), '1 message waiting · goes out when this reply finishes');
  assert.equal(queueLabel(3, true), '3 messages waiting · they go out one by one when this reply finishes');
  assert.equal(queueLabel(1, false), '1 message waiting · not sent yet');
  assert.equal(queueLabel(2, false), '2 messages waiting · not sent yet');
});

test('a waiting message shows as one line', () => {
  assert.equal(previewOf({ content: '  Also check\n\nthe  logs  ' }), 'Also check the logs');
  assert.equal(previewOf({ content: '', images: ['data:a'] }), T.image);
  assert.equal(previewOf({ content: ' ', images: ['data:a', 'data:b'] }), '2 images');
  const long = previewOf({ content: 'x'.repeat(400) });
  assert.equal(long.length, 301);
  assert.ok(long.endsWith('…'));
  assert.equal(previewOf(null), T.image);
});

test('the queue of a chat or an event: absent means none, junk is left out', () => {
  assert.deepEqual(queueOf({}), []);
  assert.deepEqual(queueOf(null), []);
  assert.deepEqual(queueOf({ queue: 'x' }), []);
  assert.deepEqual(queueOf({ queue: [null, 5, { id: 1 }, { id: 'a1', content: 'hi' }] }), [{ id: 'a1', content: 'hi' }]);
});

test('only a PC that lists "queue" keeps a queue', () => {
  assert.equal(canQueue({ features: ['tools', 'queue'] }), true);
  assert.equal(canQueue({ features: ['tools'] }), false);
  assert.equal(canQueue({}), false);
  assert.equal(canQueue(null), false);
});

test('queue news on the stream that is older than the page’s own change is skipped until the stream catches up', () => {
  const a = { id: 'a', content: 'Also, what about roses?' };
  const b = { id: 'b', content: 'And tulips?' };
  const b2 = { id: 'b', content: 'And tulips in spring?' };
  assert.equal(queueKey([a, b]), queueKey([{ ...a }, { ...b }]));
  assert.notEqual(queueKey([a, b]), queueKey([a, b2]));
  assert.notEqual(queueKey([a]), queueKey([a, b]));
  assert.notEqual(queueKey([{ ...a, images: ['x'] }]), queueKey([a]));
  // Two messages added quickly: the stream's news of the first comes after the answer to the second.
  let wait = ownQueueWait([], [a], 1000);
  wait = ownQueueWait([a], [a, b], 1100, wait);
  let news = streamQueueNews(wait, [a], 1200);
  assert.equal(news.apply, false, 'older news was shown');
  news = streamQueueNews(news.wait, [a, b], 1300);
  assert.deepEqual(news, { apply: true, wait: null });
  // Caught up: news after it (another device) is shown.
  assert.equal(streamQueueNews(news.wait, [a], 1400).apply, true);
  // The stream's news came before the answer: nothing to wait for.
  assert.equal(ownQueueWait([a, b2], [a, b2], 2000), null);
  // A wait already going on is kept when an answer shows nothing new.
  const w = { key: queueKey([a, b2]), until: 9000 };
  assert.equal(ownQueueWait([a, b2], [a, b2], 2000, w), w);
  // Never longer than CATCH_UP_MS: then the stream's news is shown again.
  wait = ownQueueWait([a], [a, b], 5000);
  assert.equal(streamQueueNews(wait, [a], 5000 + CATCH_UP_MS - 1).apply, false);
  assert.deepEqual(streamQueueNews(wait, [a], 5000 + CATCH_UP_MS), { apply: true, wait: null });
  // No wait: everything is shown.
  assert.deepEqual(streamQueueNews(null, [], 1), { apply: true, wait: null });
});
