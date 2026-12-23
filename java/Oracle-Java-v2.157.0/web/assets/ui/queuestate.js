// Messages waiting to be sent (docs/API.md, "Waiting messages"): while a reply is being written,
// a message sent from the message box waits in the chat's queue on the PC and goes out by itself
// when the reply finishes well. They are shown as compact rows above the message box, each with
// "Send now" (stops the reply, keeping what was written, and sends this one), Edit and Remove.
// This module holds the words and the small helpers; it is pure, so tests/web/queue.test.mjs can
// check it. The rows themselves are drawn by ui/queue.js.

export const T = {
  region: 'Messages waiting to be sent',
  afterReply: (n) => (n === 1 ? '1 message waiting · goes out when this reply finishes' : `${n} messages waiting · they go out one by one when this reply finishes`),
  held: (n) => (n === 1 ? '1 message waiting · not sent yet' : `${n} messages waiting · not sent yet`),
  sendNow: 'Send now',
  sendNowTip: 'Stop the reply and send this now',
  sendNowIdleTip: 'Send this now',
  edit: 'Edit',
  remove: 'Remove',
  save: 'Save',
  cancel: 'Cancel',
  editLabel: 'Edit the waiting message',
  image: 'Image',
  images: (n) => `${n} images`,
  queued: 'Added to the queue. It goes out when the reply finishes.',
};

/** The line above the rows. */
export function queueLabel(n, generating) {
  return generating ? T.afterReply(n) : T.held(n);
}

/** One line of a waiting message: its text (whitespace folded), else what it carries. */
export function previewOf(item) {
  const text = String(item?.content || '').replace(/\s+/g, ' ').trim();
  if (text) return text.length > 300 ? `${text.slice(0, 300)}…` : text;
  const n = Array.isArray(item?.images) ? item.images.length : 0;
  return n > 1 ? T.images(n) : T.image;
}

/** The chat's waiting messages, as the PC sent them (absent: none). */
export function queueOf(chat) {
  return Array.isArray(chat?.queue) ? chat.queue.filter((q) => q && typeof q.id === 'string') : [];
}

/** What tells two queues apart (ids, words, pictures, levels): equal keys show the same rows. */
export function queueKey(queue) {
  return JSON.stringify((Array.isArray(queue) ? queue : []).map((q) => [
    q?.id || '', q?.content || '', Array.isArray(q?.images) ? q.images.length : 0, q?.effort || '']));
}

// The PC answers this page's own change of the queue at once, and tells the chat's stream too,
// where the news can come late: behind the words of the reply being written. So news on the
// stream can be older than what the page already shows. Until the stream has caught up with the
// page's own change (for a few seconds at most), older news is skipped; otherwise a message just
// added would vanish for a moment, and one being edited would close.
export const CATCH_UP_MS = 4000;

/**
 * The PC answered this page's own change with ``queue``; ``shown``: what the page shows now,
 * ``wait``: the stream not caught up yet ({key, until}) or null. Returns the wait from now on
 * (the same one when the answer is what the page shows already: the stream's news came first).
 */
export function ownQueueWait(shown, queue, now, wait = null) {
  const key = queueKey(queue);
  return key === queueKey(shown) ? wait : { key, until: now + CATCH_UP_MS };
}

/** News about the queue on the chat's stream: {apply, wait}: show it or not, and the wait from now on. */
export function streamQueueNews(wait, queue, now) {
  if (!wait || now >= wait.until || queueKey(queue) === wait.key) return { apply: true, wait: null };
  return { apply: false, wait };
}

/** Whether this PC can keep a queue (Status.features has "queue"). */
export function canQueue(status) {
  return Array.isArray(status?.features) && status.features.includes('queue');
}

