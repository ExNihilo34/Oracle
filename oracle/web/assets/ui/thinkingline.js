// The line that shows Oracle is working before the answer starts (Oracle 3.7): a small ring that
// blinks, a word that changes every few seconds and is written letter by letter, and how long it
// has been. The iPhone app and the Windows app have the same words, times and order
// (ios/Oracle/Support/ThinkingLine.swift, desktop .../windows/src/ThinkingLine.cs): a reply that is
// open on two devices says the same thing on both. Change all three together.
//
// The words are only a sign of life. They never say what the model thinks: that is in the row's
// own text, once the model writes it.
//
// The functions at the top are pure (tests/web/thinkingline.test.mjs); thinkingLine() makes the
// elements.

export const WORDS = Object.freeze(['Thinking', 'Pondering', 'Reasoning', 'Considering', 'Working it out', 'Connecting the dots',
  'Weighing it up', 'Looking closer', 'Piecing it together', 'Following the thread', 'Sifting', 'Decoding']);
export const WORD_MS = 4000; // how long a word stays
export const LETTER_MS = 35; // between two letters of a new word
export const TIME_AFTER_MS = 3000; // a quick reply shows no time
const MAX_MS = 24 * 3600 * 1000;

/** Where a reply's words start: the same on every device, from the reply's id. */
export function seedOf(id) {
  let sum = 0;
  for (const ch of String(id || '')) sum = (sum + ch.codePointAt(0)) % 9973;
  return sum;
}

/** The word after `ms` of work: "Thinking" first, then the others in an order of the reply's own. */
export function wordAt(seed, ms) {
  const n = Math.floor(Math.max(0, ms) / WORD_MS);
  return n === 0 ? WORDS[0] : WORDS[1 + ((seed + (n - 1) * 5) % (WORDS.length - 1))];
}

/** What is on screen of it: a new word is written letter by letter. still: no movement wanted. */
export function wordShown(seed, ms, still = false) {
  if (still) return `${WORDS[0]}…`;
  const whole = `${wordAt(seed, ms)}…`;
  if (ms < WORD_MS) return whole;
  return whole.slice(0, Math.floor((ms % WORD_MS) / LETTER_MS) + 1);
}

/** "12 s", "1 m 5 s", "1 h 2 m"; "" for the first seconds. */
export function timeShown(ms) {
  if (!(ms >= TIME_AFTER_MS)) return '';
  const s = Math.floor(ms / 1000);
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} m ${s % 60} s`;
  return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} m`;
}

/**
 * When the work began: when the reply was made on the machine that writes it, so a second device
 * counts from the same moment. A clock that is off (a time to come, or a day ago) is not used:
 * then it counts from `now`, when this device first saw the reply.
 */
export function startOf(createdAt, now) {
  const at = Date.parse(String(createdAt || ''));
  return Number.isFinite(at) && at <= now && now - at < MAX_MS ? at : now;
}

/**
 * The elements: {glyph, text, time, start({id, createdAt}), show(label), stop()}. show(''): the
 * changing words; show('Searching the web…'): these words, with the time; show(words, {timed:
 * false}): without it (Oracle waits for the person). `text` may be an element that exists.
 */
export function thinkingLine({ text = document.createElement('span'), still = () => false } = {}) {
  const glyph = document.createElement('span');
  glyph.className = 'think-glyph';
  glyph.setAttribute('aria-hidden', 'true');
  const time = document.createElement('span');
  time.className = 'think-time tnum';
  time.setAttribute('aria-hidden', 'true');
  let began = 0;
  let seed = 0;
  let label = null; // null: stopped
  let timed = true;
  let timer = 0;

  function draw() {
    const ms = Math.max(0, Date.now() - began);
    const words = label || wordShown(seed, ms, still());
    if (text.textContent !== words) text.textContent = words;
    const t = timed ? timeShown(ms) : '';
    if (time.textContent !== t) time.textContent = t;
    time.hidden = !t;
  }

  function tick() {
    timer = 0;
    if (label === null) return;
    // (A line that left the page stops by itself; one that is out of sight looks once a second.)
    if (!glyph.isConnected && seen) return stop();
    seen ||= glyph.isConnected;
    if (!document.hidden) draw();
    const quick = !label && !still() && !document.hidden;
    timer = setTimeout(tick, quick ? LETTER_MS : 1000 - ((Date.now() - began) % 1000) + 5);
  }
  let seen = false;

  function stop() {
    label = null;
    clearTimeout(timer);
    timer = 0;
    glyph.hidden = true;
    time.hidden = true;
  }

  stop();
  return {
    glyph, text, time, stop,
    start({ id, createdAt }) {
      began = startOf(createdAt, Date.now());
      seed = seedOf(id);
    },
    show(words, { timed: withTime = true } = {}) {
      if (!began) began = Date.now();
      label = words;
      timed = withTime;
      glyph.hidden = false;
      glyph.classList.toggle('is-waiting', !withTime);
      seen = glyph.isConnected;
      draw();
      clearTimeout(timer);
      timer = setTimeout(tick, LETTER_MS);
    },
  };
}
