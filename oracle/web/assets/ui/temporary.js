// Temporary chats (Oracle 3.10, from the native Windows app). The PC keeps such a chat in its
// memory only: it is in no list, nothing in it is remembered or learned from, and it is deleted
// when the person leaves it (with a moment to go back) or when Oracle closes. "Keep this chat"
// makes it an ordinary one. This page keeps no draft of it either (ui/chat.js).
import { api } from '../api.js';
import { h, icon } from './dom.js';
import { state, set, navigate } from './store.js';
import { toast } from './toasts.js';
import { addToolRow, addToolPill, toolRow } from './toolsmenu.js';

export const T = Object.freeze({
  label: 'Temporary chat',
  help: 'Not saved, and deleted when you leave it',
  bar: 'Temporary chat, deleted when you leave it',
  keep: 'Keep this chat',
  kept: 'This chat is saved now.',
  left: 'The temporary chat is being deleted.',
  back: 'Go back',
  off: 'Turn off temporary chat',
});
/** How long "Go back" is offered before the chat is really deleted. */
export const LEAVE_MS = 8000;

export const temporarySupported = () => Array.isArray(state.status?.features) && state.status.features.includes('temporary');

const onNewChat = () => state.route.name === 'new' && (!state.chat || !!state.chat._draft);

/** Is the open chat temporary, or the one that is about to be made? */
export const isTemporary = () => (state.chat && !state.chat._draft ? state.chat.temporary === true : onNewChat() && state.draftTemporary === true);

export function setDraftTemporary(on) {
  if (!!state.draftTemporary !== !!on) set({ draftTemporary: !!on, draftTools: { ...(state.draftTools || {}) } });
}

let wanted = false; // the quick jump asked for one: the new-chat screen that opens next starts with it
export const askTemporary = () => { wanted = temporarySupported(); };
/** The new-chat screen opened: temporary only when it was asked for. */
export function startDraft() {
  setDraftTemporary(wanted);
  wanted = false;
}

/** What POST /api/chats gets for it. */
export const temporaryBody = () => (state.draftTemporary === true && temporarySupported() ? { temporary: true } : {});

const leaving = new Map(); // chat id -> {timer (deletes it), note (the notice with "Go back")}

const forget = (id, keepalive = false) => {
  leaving.delete(id);
  const path = `/api/chats/${encodeURIComponent(id)}`;
  if (!keepalive) return api.del(path).catch(() => {});
  // (The page is closing: the request goes on without it. The PC deletes what is missed after a day.)
  return fetch(path, { method: 'DELETE', credentials: 'same-origin', keepalive: true, headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
};

/** The person went somewhere else. */
export function leaveTemporary(chat) {
  if (!chat?.id || chat.temporary !== true || leaving.has(chat.id)) return;
  const { id } = chat;
  if (!chat.messages?.length) { forget(id); return; }
  const timer = setTimeout(() => forget(id), LEAVE_MS);
  const note = toast(T.left, { duration: LEAVE_MS - 500, key: `temporary-${id}`, action: { label: T.back, onClick: () => navigate(`#/chat/${encodeURIComponent(id)}`) } });
  leaving.set(id, { timer, note });
}

/** It is open again: it stays. */
export function staysOpen(id) {
  if (!leaving.has(id)) return;
  const { timer, note } = leaving.get(id);
  clearTimeout(timer);
  note?._dismiss?.();
  leaving.delete(id);
}

/** Make the open temporary chat an ordinary one. Resolves true when it is saved. */
export async function keepChat(chat) {
  if (!chat?.id) return false;
  try {
    await api.post(`/api/chats/${encodeURIComponent(chat.id)}/keep`, {});
    delete chat.temporary;
    toast(T.kept, { kind: 'success' });
    return true;
  } catch (err) {
    toast(err.message, { kind: 'error' });
    return false;
  }
}

/** The line above a temporary conversation. */
export function temporaryBar(onKeep) {
  const keep = h('button', { type: 'button', class: 'link-btn' }, T.keep);
  keep.addEventListener('click', onKeep);
  return h('div', { class: 'temp-bar', role: 'note', hidden: true }, icon('clock', 14), h('span', {}, T.bar), keep);
}

export function initTemporary() {
  window.addEventListener('pagehide', () => { for (const [id, { timer }] of leaving) { clearTimeout(timer); forget(id, true); } });
  addToolRow(() => (temporarySupported() && onNewChat() ? toolRow({
    id: 'temporary', iconName: 'clock', label: T.label, help: T.help, checked: state.draftTemporary === true,
    onToggle: (next) => setDraftTemporary(next),
  }) : null));
  addToolPill(() => {
    if (!onNewChat() || state.draftTemporary !== true) return null;
    const off = h('button', { type: 'button', class: 'tool-pill-x', 'aria-label': T.off, 'data-tip': 'Turn off' }, icon('x', 16));
    off.addEventListener('click', () => setDraftTemporary(false));
    const round = h('button', { type: 'button', class: 'tool-pill is-icon only-phone', 'aria-label': `${T.label} is on. Turn off`, 'data-tip': T.off }, icon('clock', 16));
    round.addEventListener('click', () => setDraftTemporary(false));
    return { key: 'temporary', nodes: [h('span', { class: 'tool-pill only-desktop' }, icon('clock', 16), h('span', { class: 'tool-pill-label' }, 'Temporary'), off), round] };
  });
}
