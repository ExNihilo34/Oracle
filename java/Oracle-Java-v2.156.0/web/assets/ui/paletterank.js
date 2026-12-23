// How the quick-jump (Ctrl+K, ui/palette.js) orders what matches the words typed. No DOM:
// tests/web/polish.test.mjs runs it.
//
// A match scores higher when it is closer to what was typed:
//   the whole label (100) > the label's start (80) > the start of a word (60) > anywhere inside
//   (40) > every letter in order and close together, as in "nwc" for "New chat" (20, less with
//   more gaps).
// Each word typed must match on its own ("plan lis" finds "Plan a weekend in Lisbon"); the score
// is that of the weakest word. Keywords (other names for an action, like "preferences" for
// Settings) count a little less than the label. Ties keep the order the items came in (the
// newest chats first).

/** Lower case without accents, so "Cafe" finds "Café". */
export function fold(text) {
  return String(text || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
}

function wordStarts(text) {
  const starts = [0];
  for (let i = 1; i < text.length; i++) {
    if (/[\s\-_/.,:;·(]/.test(text[i - 1]) && !/\s/.test(text[i])) starts.push(i);
  }
  return starts;
}

/** The score of one typed word against one text (folded), 0 when it doesn't match. */
export function scoreWord(word, text) {
  if (!word) return 0;
  if (text === word) return 100;
  if (text.startsWith(word)) return 80;
  const at = text.indexOf(word);
  if (at >= 0) return wordStarts(text).some((s) => text.startsWith(word, s)) ? 60 : 40;
  // Every letter in order, close together ("nwc" in "new chat", not "lis" across "explain how
  // transformers"): fewer gaps score higher, never above a plain substring.
  if (word.length < 2) return 0; // one letter anywhere says nothing
  let i = 0;
  let gaps = 0;
  let first = -1;
  let last = -1;
  for (const ch of word) {
    const found = text.indexOf(ch, i);
    if (found < 0) return 0;
    if (first < 0) first = found;
    if (last >= 0 && found > last + 1) gaps++;
    last = found;
    i = found + 1;
  }
  if (last - first + 1 > word.length * 3) return 0;
  return Math.max(5, 20 - 3 * gaps);
}

/** The score of what was typed (query) against an item {label, keywords?}; 0 = no match. */
export function scoreItem(query, item) {
  const words = fold(query).split(/\s+/).filter(Boolean);
  if (!words.length) return 1;
  const label = fold(item.label);
  const keys = fold((item.keywords || []).join(' '));
  let worst = Infinity;
  for (const w of words) {
    const s = Math.max(scoreWord(w, label), Math.round(scoreWord(w, keys) * 0.85));
    if (!s) return 0;
    worst = Math.min(worst, s);
  }
  // The whole query as typed, found as one piece in the label, beats loose words.
  const whole = fold(query).trim();
  if (words.length > 1 && label.includes(whole)) worst = Math.max(worst, label.startsWith(whole) ? 80 : 60);
  return worst;
}

/**
 * The items that match, best first (ties in the order given), at most limit of them. With
 * nothing typed every item matches, in the order given.
 */
export function rank(items, query, limit = Infinity) {
  const scored = [];
  items.forEach((item, i) => {
    const s = scoreItem(query, item);
    if (s > 0) scored.push({ item, s, i });
  });
  scored.sort((a, b) => b.s - a.s || a.i - b.i);
  return scored.slice(0, limit).map((x) => x.item);
}
