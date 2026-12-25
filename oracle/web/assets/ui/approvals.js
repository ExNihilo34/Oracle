// Ask or Auto (Oracle 3.7): who answers when a reply asks before a folder change or a program.
// "Ask" is the person, every time. With "Auto" the PC says yes by itself where little can go wrong
// (oracle/autopilot.py has the rules) and asks about the rest, saying why.
//
// The mode belongs to the machine that keeps the chats, so every device shows the same one: it is
// read from Status.approvals and set with PUT /api/approvals. A row in the "+" menu switches it, a
// pill shows that it is on. An Oracle without it (no "approvals" in Status.features) shows neither.
import { api } from '../api.js';
import { h, icon, storage } from './dom.js';
import { state, notify } from './store.js';
import { confirmDialog } from './overlay.js';
import { toast } from './toasts.js';
import { addToolRow, addToolPill, toolRow } from './toolsmenu.js';

// (The iPhone app and the Windows app have the same words.)
export const T = Object.freeze({
  row: 'Auto',
  help: 'Allow low-risk actions without asking',
  title: 'Turn on Auto?',
  message: 'Oracle will make small changes in folders you shared and run plain calculations without asking first. '
    + 'It still asks before it deletes, sends or runs anything else, and about anything that looks like trading or money. '
    + 'Auto can misjudge an action. You can undo folder changes for 7 days. This applies to all your devices.',
  confirm: 'Turn on Auto',
  on: 'Auto is on. Turn off',
  off: 'Turn off Auto',
  allowed: 'Allowed by Auto',
  asking: (why) => `Auto is asking because ${why}.`,
});

export function hasApprovals(status = state.status) {
  return Array.isArray(status?.features) && status.features.includes('approvals');
}

export function autoOn(status = state.status) {
  return hasApprovals(status) && status.approvals?.mode === 'auto';
}

/** Choose the mode; the first time Auto is switched on in this browser, say what it does. */
export async function setAuto(next) {
  if (next && storage('autoSeen') !== '1') {
    if (!await confirmDialog({ title: T.title, message: T.message, confirm: T.confirm })) return false;
    storage('autoSeen', '1');
  }
  try {
    const got = await api.put('/api/approvals', { mode: next ? 'auto' : 'ask' });
    // (The PC's next status says so too; until it comes, the row and the pill don't flicker.)
    if (state.status) state.status.approvals = { mode: got?.mode === 'auto' ? 'auto' : 'ask' };
    notify('status');
    return true;
  } catch (err) {
    toast(err.message, { kind: 'error' });
    return false;
  }
}

export function initApprovals() {
  addToolRow(({ close }) => (hasApprovals() ? toolRow({
    id: 'auto', iconName: 'shieldCheck', label: T.row, help: T.help, checked: autoOn(),
    onToggle: (next) => {
      if (next) close(); // (the question opens where the menu was)
      setAuto(next);
    },
  }) : null));
  addToolPill(() => {
    if (!autoOn()) return null;
    const x = h('button', { type: 'button', class: 'tool-pill-x', 'aria-label': T.off, 'data-tip': 'Turn off' }, icon('x', 16));
    x.addEventListener('click', () => setAuto(false));
    const round = h('button', { type: 'button', class: 'tool-pill is-icon only-phone', 'aria-label': T.on, 'data-tip': T.on }, icon('shieldCheck', 16));
    round.addEventListener('click', () => setAuto(false));
    return { key: 'auto', nodes: [h('span', { class: 'tool-pill only-desktop', 'data-tip': T.help }, icon('shieldCheck', 16), h('span', { class: 'tool-pill-label' }, T.row), x), round] };
  });
}
