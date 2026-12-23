// Oracle's memory (2.1): what the page says about it. Pure, so the tests can read it
// (tests/web/memory.test.mjs). The notes themselves are the PC's (docs/API.md, "Memory").

export const T = Object.freeze({
  appTitle: "Oracle's memory",
  projectTitle: 'Project memory',
  appHelp: 'Add facts or preferences you want Oracle to use across chats. You choose what to save here.',
  projectHelp: 'Save decisions or facts for this project. Only chats in this project can use these notes.',
  empty: 'Add a note about yourself or how you like answers.',
  projectEmpty: 'Add a note to share with chats in this project.',
  off: 'These notes are saved. Turn on “Remember across chats” in Settings → Memory to use them in replies.',
  factsHelp: 'One fact per line.',
  addNote: 'Add a note',
  recent: 'Learned lately',
  clearTitle: 'Clear this memory?',
  clearMessage: 'Every note in it is deleted. This cannot be undone.',
  learning: 'Updating memory…',
});

const str = (v) => (typeof v === 'string' ? v : '');

/** Does this Oracle have a memory (2.1)? */
export function memorySupported(status) {
  return Array.isArray(status?.features) && status.features.includes('memory');
}

/** The API path of a memory: the app's ("app") or a project's (its id). */
export function memoryPath(scope) {
  return scope === 'app' || !scope ? '/api/memory' : `/api/projects/${encodeURIComponent(scope)}/memory`;
}

/** The notes of an answer, cleaned: [{id, name, facts, chars, updatedAt}], in the PC's order. */
export function notesOf(memory) {
  const list = Array.isArray(memory?.notes) ? memory.notes : [];
  return list.filter((n) => n && typeof n === 'object' && /^[a-z0-9][a-z0-9-]{0,47}$/.test(str(n.id)))
    .map((n) => ({
      id: n.id,
      name: str(n.name).trim() || n.id,
      facts: Number.isInteger(n.facts) && n.facts >= 0 ? n.facts : 0,
      chars: Number.isInteger(n.chars) && n.chars >= 0 ? n.chars : 0,
      updatedAt: str(n.updatedAt),
    }));
}

/** "3 facts" / "1 fact" / "Empty". */
export function factsText(n) {
  return n > 0 ? `${n} ${n === 1 ? 'fact' : 'facts'}` : 'Empty';
}

/** "4 notes · 17 facts", or '' for an empty memory. */
export function memoryLine(memory) {
  const notes = notesOf(memory);
  if (!notes.length) return '';
  const facts = notes.reduce((sum, n) => sum + n.facts, 0);
  return `${notes.length} ${notes.length === 1 ? 'note' : 'notes'} · ${factsText(facts).toLowerCase()}`;
}

const VERBS = { remember: 'Remembered', forget: 'Forgot', tidy: 'Tidied' };

/**
 * What Oracle learned or dropped by itself, as lines: [{verb, subject, fact, from, at}]. A change
 * with an action this page doesn't know is left out.
 */
export function recentOf(memory, limit = 12) {
  const list = Array.isArray(memory?.recent) ? memory.recent : [];
  const out = [];
  for (const c of list) {
    if (!c || typeof c !== 'object' || !VERBS[c.action]) continue;
    out.push({
      verb: VERBS[c.action],
      subject: str(c.subject).trim(),
      fact: c.action === 'tidy' ? '' : str(c.fact).trim(),
      from: str(c.chatTitle).trim(),
      chatId: /^[0-9a-f]{16}$/.test(str(c.chatId)) ? c.chatId : '',
      at: str(c.at),
    });
    if (out.length >= limit) break;
  }
  return out;
}

/** The facts of a note's text as the editor shows them: one per line, without the "- " in front. */
export function editorText(text) {
  return str(text).split('\n').map((line) => line.replace(/^\s*[-*•]\s+/, '').trimEnd()).filter((line, i, all) => line || (i > 0 && i < all.length - 1))
    .join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

/** The text to save from what the editor holds: every line that says something becomes "- fact". */
export function noteText(value) {
  return str(value).split('\n').map((line) => line.replace(/^\s*[-*•]\s+/, '').trim()).filter(Boolean).map((line) => `- ${line}`).join('\n');
}

/** Has the editor something that isn't saved yet? */
export function isDirty(note, name, value) {
  if (!note) return !!(str(name).trim() || str(value).trim());
  return str(name).trim() !== str(note.name).trim() || noteText(value) !== noteText(note.text);
}
