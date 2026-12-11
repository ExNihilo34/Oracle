// Reminders (Oracle 2.6): a model sets one when the person asks ("remind me tomorrow at nine").
// When it is due, the PC writes it into the chat it was set in and counts it in
// Status.reminders.unseen until someone closes it. This module shows it in this window (a notice
// that stays until it is closed, in every open window; closing it in one closes it in all) and
// draws the list in Settings → Tools. The pure parts are in ui/ownstate.js.
import { h, iconButton } from './dom.js';
import { api } from '../api.js';
import { state, on, navigate } from './store.js';
import { toast } from './toasts.js';
import { refreshChats } from './chatops.js';
import { ownSupported, remindersOf, unseenOf, noticeText, reminderLine } from './ownstate.js';

export const T = Object.freeze({
  heading: 'Reminders',
  none: 'No reminders are waiting. Ask in any chat, for example “Remind me tomorrow at 9 to call the dentist.”',
  shownHeading: 'Shown in the last week',
  open: 'Open chat',
  close: 'Got it',
  remove: 'Delete this reminder',
  removed: 'Reminder deleted',
  late: 'Shown late: Oracle wasn’t running',
  note: 'Oracle has to be running when a reminder is due. If it isn’t, the reminder is shown as soon as Oracle starts.',
});

const notices = new Map(); // reminder id -> its notice in this window
const listeners = new Set(); // who wants to hear that the list was read again (Settings)
let latest = null; // the last answer of GET /api/reminders
let loading = null;

/** Read the reminders from the PC (one request at a time). Returns the list, or the one before. */
export async function loadReminders() {
  if (!loading) {
    loading = (async () => {
      try {
        latest = await api.get('/api/reminders');
        for (const fn of listeners) fn(latest);
      } catch { /* an older PC, or it can't be reached: what we have stays */ }
      loading = null;
      return latest;
    })();
  }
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
    fresh = true;
    const done = () => {
      notices.delete(r.id);
      markSeen(r);
    };
    const hasChat = !!r.chatId && state.chats.some((c) => c.id === r.chatId);
    const here = state.route.name === 'chat' && state.route.id === r.chatId;
    notices.set(r.id, toast(noticeText(r), {
      sticky: true,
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
  let version = null;
  on('status chatsLoaded', async () => {
    if (!ownSupported(state.status) || !state.chatsLoaded) return;
    const now = state.status?.reminders || {};
    if (now.version === version) return;
    const first = version === null;
    version = now.version;
    // (At start only when something is due: most of the time there is nothing to ask about.)
    if (first && !(now.unseen > 0)) return;
    const data = await loadReminders();
    if (data) showNotices(data);
  });
}

/**
 * Settings → Tools: the reminders that wait and the ones shown lately, each with Delete: two
 * sections (the second only while it has something). ``row`` is the settings page's own builder;
 * ``ctx.watch`` follows the status.
 */
export function remindersSettings(ctx, { row }) {
  const waitingBody = h('div', { class: 'group-body', 'aria-live': 'polite' });
  const shownBody = h('div', { class: 'group-body' });
  const waitingSection = h('section', { class: 'group' }, h('div', { class: 'group-label' }, h('span', {}, T.heading)), waitingBody,
    h('p', { class: 'group-note' }, T.note));
  const shownSection = h('section', { class: 'group', hidden: true }, h('div', { class: 'group-label' }, h('span', {}, T.shownHeading)), shownBody);
  const plain = (text) => h('div', { class: 'row' }, h('div', { class: 'row-text' }, h('div', { class: 'row-desc' }, text)));

  function line(r, now) {
    const del = iconButton('trash', T.remove, { size: 16, cls: 'sm', onClick: async () => {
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

  function draw(data) {
    const { waiting, shown } = remindersOf(data);
    const now = new Date();
    waitingBody.replaceChildren(...(waiting.length ? waiting.map((r) => line(r, now)) : [plain(T.none)]));
    shownSection.hidden = !shown.length;
    shownBody.replaceChildren(...shown.map((r) => line(r, now)));
  }

  listeners.add(draw);
  ctx.cleanup(() => listeners.delete(draw));
  let version = state.status?.reminders?.version;
  ctx.watch('status', () => {
    const v = state.status?.reminders?.version;
    if (v === version) return;
    version = v;
    loadReminders();
  });
  if (latest) draw(latest);
  else waitingBody.replaceChildren(h('div', { class: 'row' }, h('div', { class: 'row-text' }, h('div', { class: 'skeleton-line', style: { width: '40%' } }))));
  loadReminders();
  return [waitingSection, shownSection];
}
