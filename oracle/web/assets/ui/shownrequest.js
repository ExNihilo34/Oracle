// How a request that waits for the person's answer is written on the page (Oracle 3.10, from the
// native Windows app). Nothing is dropped without a word:
//   * a value that looks like a key or a password is covered, counted, and can be shown;
//   * a character nobody could see, or that changes the reading order, is written out (⟦U+202E⟧).
// Only what is drawn changes: the PC runs exactly what it asked about.
//
// No DOM here: tests/web/shownrequest.test.mjs runs it.

export const COVERED = '[covered]';
/** More invisible characters than this in a row can carry a hidden message: that can't be allowed. */
export const LONGEST_HIDDEN_RUN = 8;

const PEM = '-----BEGIN [A-Z ]*PRIVATE KEY';
const PEM_END = '-----END [A-Z ]*PRIVATE KEY-----';
const FIELD = '\\b(?:password|passwd|passphrase|passcode|(?:(?:access|refresh|session|auth|id)[_ -]?)?token|api[_ -]?key|authorization|(?:client[_ -]?)?secret|private[_ -]?key)["\']?\\s*[:=]\\s*';
const WORD = '\\p{L}\\d_+=!@%.*~/:?&-';

// Each pattern: group 1 is what stands before the value, group 2 the value. A key's prefix must
// start outside a word, so the end of "task-…" is never taken for one.
const KEYS = [
  new RegExp(`((?<![A-Za-z0-9_-]))(sk-(?=[A-Za-z0-9_-]*[0-9])[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}(?![A-Za-z0-9]))`, 'gu'),
  /(\bbearer\s+)([A-Za-z0-9._~+/=-]{8,})/giu,
  new RegExp(`()(${PEM}[\\s\\S]*?(?:${PEM_END}|$))`, 'gu'),
];
// (only a value with a letter and a digit counts: "password: required" is no password)
const LABELLED = [
  new RegExp(`(${FIELD}")([^"\\r\\n]{8,})(?="|$)`, 'gimu'),
  new RegExp(`(${FIELD}')([^'\\r\\n]{8,})(?='|$)`, 'gimu'),
  new RegExp(`(${FIELD})([${WORD}]{8,})(?![${WORD}]|\\s*[(\\[])`, 'giu'),
];
const literal = (v) => /\p{L}/u.test(v) && /\p{Nd}/u.test(v);
// One unbroken word, as keys are, or a whole private key. Anything else found beside a word like
// "password" could just as well be part of a program.
const PLAIN = new RegExp(`^(?:[A-Za-z0-9._~+/=@!%*?&:$^#-]{1,4096}|${PEM}-----(?:[\\sA-Za-z0-9+/=]|\\\\[nr])*${PEM_END})$`, 'u');

/** Where the values that look like keys or passwords stand: [{start, end}], in order. */
export function secretValues(text) {
  const found = [];
  const add = (m) => {
    const start = m.index + m[1].length;
    const end = start + m[2].length;
    if (!found.some((f) => start < f.end && end > f.start)) found.push({ start, end });
  };
  for (const re of KEYS) for (const m of text.matchAll(re)) add(m);
  for (const re of LABELLED) for (const m of text.matchAll(re)) if (literal(m[2])) add(m);
  return found.sort((a, b) => a.start - b.start);
}

const UNSEEN = /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}\p{Co}\p{Cs}\uFE00-\uFE0F\u{E0100}-\u{E01EF}\u115F\u1160\u3164\uFFA0\u2800]/u;
const PICTURE = /[\p{So}\p{Sm}\p{Sk}\u203C\u2049#*0-9]/u;

/** The text with every unseen character written out: {text, marked, longest (the longest run)}. */
export function writeOut(text) {
  const chars = Array.from(text);
  let out = '';
  let marked = 0;
  let longest = 0;
  let run = 0;
  chars.forEach((c, i) => {
    const before = chars[i - 1] || '';
    const next = chars[i + 1] || '';
    // An emoji's own parts: the style mark after a symbol, and the joiner between two.
    const style = (c === '\uFE0E' || c === '\uFE0F') && PICTURE.test(before);
    const joiner = c === '\u200D' && (PICTURE.test(before) || before === '\uFE0F') && PICTURE.test(next) && next.codePointAt(0) > 0xFF;
    const lineEnd = c === '\r' && next === '\n';
    if (c === '\n' || c === '\t' || style || joiner || lineEnd || !UNSEEN.test(c)) {
      out += c;
      run = 0;
      return;
    }
    out += `⟦U+${c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')}⟧`;
    marked += 1;
    run += 1;
    longest = Math.max(longest, run);
  });
  return { text: out, marked, longest };
}

const n = (x) => x.toLocaleString('en-US');

/**
 * What the page shows for a request:
 *   text      with keys and passwords covered
 *   whole     the same with nothing covered ('' when nothing is)
 *   mustShow  a covered part could hold a command: it must be shown before the person can allow
 *   blocked   why it can't be allowed at all ('' normally)
 *   notes     sentences for the person
 *   lines     how many lines it has
 */
export function shownRequest(raw) {
  const text = typeof raw === 'string' ? raw : '';
  const values = secretValues(text);
  const all = writeOut(text);
  let shown = '';
  let at = 0;
  for (const v of values) {
    shown += writeOut(text.slice(at, v.start)).text + COVERED;
    at = v.end;
  }
  shown += writeOut(text.slice(at)).text;
  const mustShow = values.some((v) => !PLAIN.test(text.slice(v.start, v.end)));
  const notes = [];
  if (values.length) {
    notes.push(`${values.length === 1 ? 'One part looks' : `${n(values.length)} parts look`} like a key or password, so it says ${COVERED} here. Oracle uses the original.${mustShow ? ' It could also hold a command: show it before you allow this.' : ''}`);
  }
  if (all.marked) {
    notes.push(`${all.marked === 1 ? 'One character is' : `${n(all.marked)} characters are`} invisible or can change the reading order. Each is written out as ⟦U+…⟧.`);
  }
  const blocked = all.longest > LONGEST_HIDDEN_RUN
    ? `This has ${n(all.longest)} invisible characters in a row. They can carry a hidden message, so it can’t be allowed.` : '';
  return {
    text: values.length ? shown : all.text,
    whole: values.length ? all.text : '',
    mustShow, blocked, notes,
    lines: text.trim() ? text.replace(/\n$/, '').split('\n').length : 0,
  };
}

/** One line of a request (a step's detail or question) with keys covered and unseen characters written out. */
export const shownLine = (raw) => shownRequest(raw).text;

/** What stands in a reply for a covered key or password. */
export const DOTS = '••••••••';
// The end of a reply that is still being written: letters that may grow into a key wait until it is clear.
const GROWING = new RegExp(`(?:(?<![A-Za-z0-9_-])(?:sk?|sk-[A-Za-z0-9_-]*|gh?|gh[pousr]|gh[pousr]_[A-Za-z0-9]*|git?|gith|githu|github|github_|github_p|github_pa|github_pat|github_pat_[A-Za-z0-9_]*|AK?|AKI|AKIA[0-9A-Z]*)|\\bbearer\\s+[A-Za-z0-9._~+/=-]*|${FIELD}(?:"[^"\\r\\n]*|'[^'\\r\\n]*|[${WORD}]*)|-----[A-Z ]*)$`, 'iu');

/**
 * A reply with its keys and passwords covered (Oracle 3.10): {text, count}. live: it is still being
 * written, so an end that may become one is held back. Only what is drawn changes, never the chat.
 */
export function coverReply(raw, live = false) {
  let text = typeof raw === 'string' ? raw : '';
  const values = secretValues(text);
  if (live) {
    const tail = GROWING.exec(text.slice(-600));
    const cut = tail ? Math.max(0, text.length - 600) + tail.index : text.length;
    if (cut < text.length && !values.some((v) => v.end > cut)) text = text.slice(0, cut);
  }
  if (!values.length) return { text, count: 0 };
  let out = '';
  let at = 0;
  for (const v of values) {
    out += text.slice(at, v.start) + DOTS;
    at = v.end;
  }
  return { text: out + text.slice(at), count: values.length };
}

/** {href, host} of an address outside Oracle, or null (a part of this page, mail, a file of Oracle's). */
export function outside(raw, here = globalThis.location?.origin) {
  let url;
  try { url = new URL(raw); } catch { return null; }
  if (!/^https?:$/.test(url.protocol) || url.origin === here) return null;
  return { href: url.href, host: url.host };
}

/** What deserves a warning about an address, or ''. */
export function doubt({ href, host }) {
  if (/(?:^|\.)xn--/.test(host)) return 'The name uses letters that can look like others. Check that it is the site you mean.';
  if (new URL(href).username) return 'The part before the @ is not the site. It really goes to the name shown above.';
  if (/^(?:[\d.]+|\[.*\])(?::\d+)?$/.test(host)) return 'This is a bare number, not the name of a site.';
  return href.startsWith('http:') ? 'This connection is not encrypted.' : '';
}
