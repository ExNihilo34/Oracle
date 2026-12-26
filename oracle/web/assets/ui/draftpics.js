// The pictures of drafts (Oracle 3.10): they are too big for localStorage, where the words are
// (ui/drafts.js), so they are kept in this browser's IndexedDB and survive a reload. Without
// IndexedDB (a private window) they last as long as the page, as before.
import { MAX_DRAFT_AGE_MS } from './drafts.js';

export const MAX_PLACES = 12; // the oldest go first
const DB = 'oracle-drafts';
const STORE = 'pictures';

let opened = null;
function db() {
  opened ||= new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
    req.onblocked = () => reject(new Error('blocked'));
  });
  return opened;
}

const done = (req) => new Promise((resolve, reject) => {
  req.onsuccess = () => resolve(req.result);
  req.onerror = () => reject(req.error);
});

/** Which places to forget: the ones too old, then the oldest over the limit. rows: [{key, at}]. */
export function outdated(rows, now = Date.now()) {
  const fresh = rows.filter((r) => now - r.at <= MAX_DRAFT_AGE_MS).sort((a, b) => b.at - a.at);
  const keep = new Set(fresh.slice(0, MAX_PLACES).map((r) => r.key));
  return rows.filter((r) => !keep.has(r.key)).map((r) => r.key);
}

/** Keep the pictures of a place; none removes them. Never throws. */
export async function savePictures(key, images) {
  if (!key) return;
  try {
    const store = (await db()).transaction(STORE, 'readwrite').objectStore(STORE);
    if (!images.length) { await done(store.delete(key)); return; }
    await done(store.put({ at: Date.now(), images }, key));
    const [keys, values] = await Promise.all([done(store.getAllKeys()), done(store.getAll())]);
    for (const old of outdated(keys.map((k, i) => ({ key: k, at: Number(values[i]?.at) || 0 })))) store.delete(old);
  } catch { /* full, or not allowed: they last as long as the page */ }
}

/** The pictures kept for a place ([] when none). Never throws. */
export async function loadPictures(key) {
  if (!key) return [];
  try {
    const got = await done((await db()).transaction(STORE).objectStore(STORE).get(key));
    return got && Array.isArray(got.images) && Date.now() - got.at <= MAX_DRAFT_AGE_MS ? got.images : [];
  } catch {
    return [];
  }
}
