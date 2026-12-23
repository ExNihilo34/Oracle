// Drafts (Oracle 3.0): what was typed in the message box and not sent yet stays with its chat.
// Before 3.0 the box kept its words when another chat was opened, so a half-written message for
// one chat ended up in the next. Now each place has its own draft: a chat ("chat:<id>") or the
// new-chat screen ("new"). The words are kept on this device (localStorage), so they survive a
// reload too; pictures stay only while the page is open (they are too big to keep).
//
// No DOM here: tests/web/polish.test.mjs runs it with a stand-in for localStorage.

export const DRAFTS_KEY = 'oracle.drafts';
export const MAX_DRAFTS = 40; // the oldest go first
export const MAX_DRAFT_CHARS = 20000; // a pasted book is not kept whole
export const MAX_DRAFT_AGE_MS = 30 * 24 * 3600 * 1000; // a draft nobody came back to in a month

// The composer can save a draft long before Java validates a message. Exclude common
// credential formats at the browser boundary too, including unfinished assignments.
const privateText = /-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|\bBearer\s+[\w.\-+/]{16,}|\b(?:sk-|ghp_|github_pat_)[\w-]{8,}|^[ \t]*(?:[\w-]+[_-])?(?:api[_-]?key|password|access[_-]?token)[ \t]*[:=]/im;

function defaultStore() {
  try { return globalThis.localStorage || null; } catch { return null; }
}

function readAll(store) {
  if (!store) return {};
  try {
    const all = JSON.parse(store.getItem(DRAFTS_KEY) || '{}');
    return all && typeof all === 'object' && !Array.isArray(all) ? all : {};
  } catch {
    return {};
  }
}

function writeAll(store, all) {
  if (!store) return;
  try {
    if (Object.keys(all).length) store.setItem(DRAFTS_KEY, JSON.stringify(all));
    else store.removeItem(DRAFTS_KEY);
  } catch { /* full or private mode: the draft lives as long as the page */ }
}

/** The place whose draft the message box shows for a route ({name, id}), or '' where there is no box. */
export function placeKey(route) {
  if (!route) return '';
  if (route.name === 'chat' && route.id) return `chat:${route.id}`;
  if (route.name === 'new') return 'new';
  return '';
}

/** The words kept for a place ('' when none). */
export function loadDraft(key, { store = defaultStore(), now = Date.now() } = {}) {
  if (!key) return '';
  const d = readAll(store)[key];
  if (!d || typeof d.t !== 'string' || privateText.test(d.t)) return '';
  if (typeof d.at === 'number' && now - d.at > MAX_DRAFT_AGE_MS) return '';
  return d.t;
}

/**
 * Keep the words typed for a place; empty (or only spaces) words remove its draft. The list keeps
 * the newest MAX_DRAFTS drafts and forgets the ones older than MAX_DRAFT_AGE_MS.
 */
export function saveDraft(key, text, { store = defaultStore(), now = Date.now() } = {}) {
  if (!key || !store) return;
  const all = readAll(store);
  const value = typeof text === 'string' ? text : '';
  const had = Object.prototype.hasOwnProperty.call(all, key);
  if (!value.trim() || privateText.test(value)) {
    if (!had) return; // nothing to forget: leave the stored list alone
    delete all[key];
  } else {
    if (had && all[key]?.t === value.slice(0, MAX_DRAFT_CHARS)) return;
    all[key] = { t: value.slice(0, MAX_DRAFT_CHARS), at: now };
  }
  writeAll(store, prune(all, now));
}

/** Forget every draft (signing out of this device). */
export function clearDrafts({ store = defaultStore() } = {}) {
  writeAll(store, {});
}

/** The drafts that are kept: not too old, at most MAX_DRAFTS, newest first. */
export function prune(all, now = Date.now()) {
  const kept = Object.entries(all)
    .filter(([, d]) => d && typeof d.t === 'string' && d.t.trim() && typeof d.at === 'number' && now - d.at <= MAX_DRAFT_AGE_MS)
    .sort((a, b) => b[1].at - a[1].at)
    .slice(0, MAX_DRAFTS);
  return Object.fromEntries(kept);
}
