// A reply that waits for the person's answer (Oracle 3.9). A question never runs out by itself, so
// a chat that asks while another one is open could wait for ever. The PC says in the list of chats
// which ones wait (ChatSummary.asking); this module shows one notice about them, with a button
// that goes there. The sidebar marks the same chats. The question itself is only in its chat:
// nobody can allow something here without having seen what it is.
import { state, on, navigate } from './store.js';
import { toast } from './toasts.js';
import { chatTitle } from './chatops.js';
import { waitingChats, waitingText } from './ownstate.js';

export const T = Object.freeze({ open: 'Open chat', later: 'Later' });

export function initAsking() {
  let shown = null; // the notice on the screen
  let words = '';
  const later = new Set(); // chats put off with "Later" (until their reply was answered or ended)
  const take = () => {
    shown?._dismiss?.();
    shown = null;
    words = '';
  };
  on('chats chatsLoaded route status', () => {
    const waits = waitingChats(state.chats, {
      open: state.route.name === 'chat' ? state.route.id : '',
      screen: state.status?.screen?.active ? state.status.screen.chatId : '',
    });
    for (const id of later) if (!state.chats.some((c) => c.id === id && c.asking === true)) later.delete(id);
    const now = waits.filter((c) => !later.has(c.id));
    if (!now.length) {
      take();
      return;
    }
    const text = waitingText(now.map(chatTitle));
    if (shown?.isConnected && text === words) return;
    take();
    words = text;
    // (the one that waits longest: the list has the newest first)
    const first = now[now.length - 1];
    shown = toast(text, {
      kind: 'warning',
      sticky: true,
      key: `asking-${first.id}-${now.length}`,
      action: [
        { label: T.open, onClick: () => { shown = null; navigate(`#/chat/${encodeURIComponent(first.id)}`); } },
        { label: T.later, onClick: () => { shown = null; for (const c of now) later.add(c.id); } },
      ],
    });
  });
}
