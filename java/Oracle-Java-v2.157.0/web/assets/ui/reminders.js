// Oracle Java schedules a reminder when a chat starts with the /remind command.
// When it is due, the PC writes it into the chat it was set in and counts it in
// Status.reminders.unseen until someone closes it. This module shows it in this window (a notice
// that stays until it is closed, in every open window; closing it in one closes it in all) and
// draws the list in Settings → Reminders. The pure parts are in ui/ownstate.js.
import { h, iconButton, keepFocus } from './dom.js';
import { api } from '../api.js';
import { state, on, navigate } from './store.js';
import { toast } from './toasts.js';
import { refreshChats } from './chatops.js';
import { ownSupported, remindersOf, unseenOf, noticeText, reminderLine, remindersMark, MAX_NOTICES } from './ownstate.js';

export const T = Object.freeze({
  heading: 'Reminders',
  none: 'No reminders are waiting. In any chat, try “/remind 15m Call the dentist”.',
  shownHeading: 'Shown in the last week',
  open: 'Open chat',
  close: 'Got it',
  remove: (message) => `Delete the reminder “${message}”`,
  removed: 'Reminder deleted',
  late: 'Shown after its scheduled time',
  note: 'Reminders appear while the Oracle Java page is open. Missed reminders appear when you reopen it.',
});

const notices = new Map(); // reminder id -> its notice in this window
const listeners = new Set(); // who wants to hear that the list was read again (Settings)
let latest = null; // the last answer of GET /api/reminders
let loading = null;
let again = false; // asked once more while a request was on its way: that answer may be too old

/**
 * Read the reminders from the PC (one request at a time). Returns the list, or the one before.
 * A call that comes while a request is on its way gets an answer asked for after it came.
 */
export async function loadReminders() {
  if (loading) {
    again = true;
    return loading;
  }
  loading = (async () => {
    do {
      again = false;
      try {
        latest = await api.get('/api/reminders');
        for (const fn of listeners) fn(latest);
      } catch (err) {
        for (const fn of listeners) fn(latest, err);
      }
    } while (again);
    loading = null;
    return latest;
  })();
  return loading;
}

async function markSeen(r) {
  try {
    await api.post(`/api/reminders/${encodeURIComponent(r.id)}/seen`, {});
  } catch { /* already gone, or closed in another window */ }
}

/** Show what is due and not closed yet; take down what was closed in another window. */
function showNotices(data) {
  const unseen = unseenOf(data);
  const ids = new Set(unseen.map((r) => r.id));
  for (const [id, el] of notices) {
    if (!ids.has(id)) {
      notices.delete(id);
      el._dismiss?.();
    }
  }
  let fresh = false;
  for (const r of unseen) {
    if (notices.has(r.id)) continue;
    if (notices.size >= MAX_NOTICES) break; // (the rest follow when these are closed)
    fresh = true;
    const done = () => {
      notices.delete(r.id);
      markSeen(r); // (the PC then counts one fewer, and the next reminder that waits is shown)
    };
    const hasChat = !!r.chatId && state.chats.some((c) => c.id === r.chatId);
    const here = state.route.name === 'chat' && state.route.id === r.chatId;
    notices.set(r.id, toast(noticeText(r), {
      sticky: true,
      key: `reminder-${r.id}`, // (two reminders with the same words are two notices)
      action: [
        hasChat && !here ? { label: T.open, onClick: () => { done(); navigate(`#/chat/${r.chatId}`); } } : null,
        { label: T.close, onClick: done },
      ],
    }));
    // The reminder is a new message in its chat: the open chat shows it at once.
    document.dispatchEvent(new CustomEvent('oracle:chat-changed', { detail: { id: r.chatId || '' } }));
  }
  if (fresh) refreshChats();
}

/** Follow Status.reminders (once, at start). */
export function initReminders() {
  let mark = null;
  on('status chatsLoaded', async () => {
    if (!ownSupported(state.status) || !state.chatsLoaded) return;
    const now = remindersMark(state.status);
    if (now === mark) return;
    const first = mark === null;
    mark = now;
    // (At start only when something is due: most of the time there is nothing to ask about.)
    if (first && !(state.status?.reminders?.unseen > 0)) return;
    const data = await loadReminders();
    if (data) showNotices(data);
  });
}

/**
 * Settings → Reminders shows upcoming and recently delivered reminders in two
 * sections (the second only while it has something). ``row`` is the settings page's own builder;
 * ``ctx.watch`` follows the status.
 */
export function remindersSettings(ctx, { row }) {
  const waitingBody = h('div', { class: 'group-body' });
  const shownBody = h('div', { class: 'group-body' });
  const waitingSection = h('section', { class: 'group' }, h('div', { class: 'group-label' }, h('span', {}, T.heading)), waitingBody,
    h('p', { class: 'group-note' }, T.note));
  const shownSection = h('section', { class: 'group', hidden: true }, h('div', { class: 'group-label' }, h('span', {}, T.shownHeading)), shownBody);
  const plain = (text) => h('div', { class: 'row' }, h('div', { class: 'row-text' }, h('div', { class: 'row-desc' }, text)));

  function line(r, now) {
    const del = iconButton('trash', T.remove(r.message), { size: 16, cls: 'sm', onClick: async () => {
      try {
        await api.del(`/api/reminders/${encodeURIComponent(r.id)}`);
        toast(T.removed);
      } catch (err) {
        toast(err.message, { kind: 'error' });
      }
      loadReminders();
    } });
    const text = [reminderLine(r, now), r.state === 'shown' && r.late === true ? T.late : ''].filter(Boolean).join(' · ');
    return row({ label: r.message, desc: text, control: del, cls: 'reminder-row' });
  }

  const sections = h('div', { class: 'reminder-sections' }, waitingSection, shownSection);

  function draw(data, error = null) {
    if (error) {
      const retry = h('button', { type: 'button', class: 'link-btn' }, 'Try again');
      retry.addEventListener('click', loadReminders);
      waitingBody.replaceChildren(plain(error.message || 'Reminders could not be loaded.'), retry);
      shownSection.hidden = true;
      return;
    }
    const { waiting, shown } = remindersOf(data);
    const now = new Date();
    // (the list is built anew: the keyboard stays on the button with the same name, if it is still there)
    keepFocus(sections, () => {
      const empty = state.settings?.reminders === false ? 'No reminders are waiting. Turn on new reminders to schedule one.' : T.none;
      waitingBody.replaceChildren(...(waiting.length ? waiting.map((r) => line(r, now)) : [plain(empty)]));
      shownSection.hidden = !shown.length;
      shownBody.replaceChildren(...shown.map((r) => line(r, now)));
    });
  }

  listeners.add(draw);
  ctx.cleanup(() => listeners.delete(draw));
  ctx.watch('settings', () => { if (latest) draw(latest); });
  let mark = remindersMark(state.status);
  ctx.watch('status', () => {
    const now = remindersMark(state.status);
    if (now === mark) return;
    mark = now;
    loadReminders();
  });
  if (latest) draw(latest);
  else waitingBody.replaceChildren(h('div', { class: 'row' }, h('div', { class: 'row-text' }, h('div', { class: 'skeleton-line', style: { width: '40%' } }))));
  loadReminders();
  return [sections];
}
