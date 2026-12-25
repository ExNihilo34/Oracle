// Oracle's own tools (Oracle 2.6): what the page needs to know about searching the text of chats
// and about reminders. Pure functions without the DOM, unit-tested (tests/web/ownstate.test.mjs).
// The parts that draw are ui/sidebar.js (the search) and ui/reminders.js.
//
// A PC that has them lists "ownTools" in Status.features; an older PC searches chat names only
// and has no reminders.

const str = (v) => (typeof v === 'string' ? v : '');

/** Does this PC's Oracle have its own tools (Status.features)? */
export function ownSupported(status) {
  return Array.isArray(status?.features) && status.features.includes('ownTools');
}

/** The shortest search the PC is asked about (one letter matches nearly every chat). */
export const MIN_SEARCH = 2;
/** How long the sidebar waits after the last key before it asks the PC. */
export const SEARCH_DELAY_MS = 250;

/** Is this what the search box holds worth a question to the PC? */
export function searchable(query) {
  return str(query).trim().length >= MIN_SEARCH;
}

/**
 * What the sidebar lists for a search. chats: the chats it may show; title: fn(chat) -> its name;
 * found: {q, hits} from GET /api/chats/search (hits of another query are ignored).
 * Returns {named, inText}: the chats whose name has the words, then the chats where only the
 * text has them, each with the passage that matched ([{chat, snippet}], the PC's order). A chat
 * the PC found by its name (all the words, in any order: "roof repair" finds "Repair of the
 * roof") is listed with the named ones, after those this page found itself.
 */
export function searchPlan(chats, query, title, found) {
  const q = str(query).trim().toLowerCase();
  const list = Array.isArray(chats) ? chats : [];
  if (!q) return { named: list, inText: [] };
  const named = list.filter((c) => str(title(c)).toLowerCase().includes(q));
  const inText = [];
  if (found && str(found.q).trim().toLowerCase() === q && Array.isArray(found.hits)) {
    const byId = new Map(list.map((c) => [c.id, c]));
    const taken = new Set(named.map((c) => c.id));
    for (const hit of found.hits) {
      const chat = byId.get(hit?.chatId);
      if (!chat || taken.has(chat.id)) continue;
      taken.add(chat.id);
      if (hit.inTitle === true) named.push(chat);
      else inText.push({ chat, snippet: str(hit.snippet).trim() });
    }
  }
  return { named, inText };
}

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

function clock(d) {
  const h = d.getHours();
  return `${h % 12 || 12}:${String(d.getMinutes()).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`;
}

/**
 * When a reminder is (or was) due, in this device's time: "Today, 3:00 PM", "Tomorrow, 9:00 AM",
 * "Yesterday, 9:00 AM", "Thu 24 Dec, 9:00 AM", and with the year when it is another one.
 */
export function whenText(iso, now = new Date()) {
  const d = new Date(str(iso));
  if (Number.isNaN(d.getTime())) return '';
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((day(d) - day(now)) / 86_400_000);
  if (days === 0) return `Today, ${clock(d)}`;
  if (days === 1) return `Tomorrow, ${clock(d)}`;
  if (days === -1) return `Yesterday, ${clock(d)}`;
  const year = d.getFullYear() === now.getFullYear() ? '' : ` ${d.getFullYear()}`;
  return `${DAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}${year}, ${clock(d)}`;
}

const isReminder = (r) => !!r && typeof r === 'object' && typeof r.id === 'string' && !!r.id && !!str(r.message).trim();

/** The reminders of GET /api/reminders that can be shown: {waiting, shown}. */
export function remindersOf(data) {
  return {
    waiting: (Array.isArray(data?.waiting) ? data.waiting : []).filter(isReminder),
    shown: (Array.isArray(data?.shown) ? data.shown : []).filter(isReminder),
  };
}

/** The shown reminders nobody has closed yet, the oldest first: the ones a window still owes. */
export function unseenOf(data) {
  return remindersOf(data).shown.filter((r) => r.seen !== true).reverse();
}

/** What a reminder's notice says in a window. */
export function noticeText(r) {
  // ("today, 3:00 PM" in the middle of a sentence; a day's name keeps its capital)
  const when = r?.late === true ? whenText(r.at).replace(/^(Today|Tomorrow|Yesterday)/, (word) => word.toLowerCase()) : '';
  return `Reminder: ${str(r?.message).trim()}${when ? ` (it was due ${when})` : ''}`;
}

/**
 * What tells a window that the reminders changed: Status.reminders as one string. Both parts
 * count. The PC's version starts again at 1 with every start, so after a restart it can be the
 * very number this window saw last while a reminder that came due meanwhile waits to be shown.
 */
export function remindersMark(status) {
  const r = status?.reminders;
  return `${Number.isFinite(r?.version) ? r.version : ''}|${Number.isFinite(r?.unseen) ? r.unseen : ''}`;
}

/** How many reminder notices one window shows at a time; the next ones follow as these close. */
export const MAX_NOTICES = 3;

/** The second line of a reminder in Settings: when, and the chat it was set in. */
export function reminderLine(r, now = new Date()) {
  const when = whenText(r?.at, now);
  const chat = str(r?.chatTitle).trim();
  return [when, chat ? `From “${chat}”` : ''].filter(Boolean).join(' · ');
}

/** The programs that run now, from the answer of GET /api/programs (anything else is left out). */
export function runningPrograms(data) {
  const list = Array.isArray(data?.programs) ? data.programs : [];
  return list.filter((p) => p && typeof p.id === 'string' && typeof p.command === 'string' && p.running === true);
}

/**
 * The chats whose reply waits for the person's answer (ChatSummary.asking, Oracle 3.9) and that
 * need a notice: not the open one (its question is on the screen), and not the one in which
 * screen control runs (ui/screen.js shows its question over every page).
 */
export function waitingChats(chats, { open = '', screen = '' } = {}) {
  return (Array.isArray(chats) ? chats : []).filter((c) => c?.asking === true && c.id !== open && c.id !== screen);
}

/** The notice about them. */
export function waitingText(titles) {
  if (titles.length === 1) return `“${titles[0]}” needs your answer: it waits until you allow or refuse its next step.`;
  return `${titles.length} chats need your answer. They wait until you allow or refuse their next step.`;
}
