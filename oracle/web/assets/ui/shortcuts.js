// Keyboard shortcuts (Oracle 3.0): Ctrl+/ (⌘/ on a Mac), the quick jump or Settings → General open
// one calm dialog that lists every shortcut Oracle has. The keys shown follow the
// computer (⌘ on a Mac, Ctrl elsewhere) and the "Enter to send" setting.
import { h, icon, iconButton, isMac } from './dom.js';
import { state } from './store.js';
import { openModal } from './overlay.js';

let shown = null;

/** The shortcuts, in groups: [{label, rows: [{does, keys: [[key, ...], ...]}]}] (a row may have two key combinations). */
export function shortcutList({ sendWithEnter = true, mac = isMac } = {}) {
  const mod = mac ? '⌘' : 'Ctrl';
  const alt = mac ? '⌥' : 'Alt';
  return [
    {
      label: 'Anywhere',
      rows: [
        { does: 'Quick jump: find a chat, project or action', keys: [[mod, 'K']] },
        { does: 'New chat', keys: [[mod, '⇧', 'O']] },
        { does: 'Previous or next chat', keys: [[alt, '↑'], [alt, '↓']] },
        { does: 'Go to the question that waits for you', keys: [[mod, '⇧', 'Y']] },
        { does: 'Show or hide the sidebar', keys: [[mod, 'B']] },
        { does: 'Show or hide the Monitor', keys: [[mod, 'J']] },
        { does: 'What Oracle may do without asking', keys: [[mod, '⇧', 'A']] },
        { does: 'Settings', keys: [[mod, ',']] },
        { does: 'Keyboard shortcuts', keys: [[mod, '/']] },
      ],
    },
    {
      label: 'Message box',
      rows: [
        sendWithEnter
          ? { does: 'Send', keys: [['Enter']] }
          : { does: 'Send', keys: [[mod, 'Enter']] },
        sendWithEnter
          ? { does: 'New line', keys: [['⇧', 'Enter']] }
          : { does: 'New line', keys: [['Enter']] },
        { does: 'Stop the reply', keys: [['Esc']] },
        { does: 'Type by voice', keys: [[mod, '⇧', 'D']] },
        { does: 'Talk with Oracle', keys: [[mod, '⇧', 'L']] },
        { does: 'Start typing from anywhere', keys: [['any letter']] },
      ],
    },
    {
      label: 'Lists and menus',
      rows: [
        { does: 'Move', keys: [['↑'], ['↓']] },
        { does: 'Open or choose', keys: [['Enter']] },
        { does: 'Close', keys: [['Esc']] },
      ],
    },
  ];
}

export const shortcutsOpen = () => !!shown;

/** Show the list (a second press closes it). */
export function openShortcuts() {
  if (shown) { shown.close(); return; }
  const id = `kb-${Math.random().toString(36).slice(2, 8)}`;
  const close = iconButton('x', 'Close', { cls: 'dialog-close' });
  const groups = shortcutList({ sendWithEnter: state.settings?.sendWithEnter !== false }).map((g) =>
    h('section', { class: 'shortcut-group' },
      h('h3', { class: 'shortcut-group-label' }, g.label),
      h('dl', { class: 'shortcut-rows' }, g.rows.map((r) => h('div', { class: 'shortcut-row' },
        h('dt', {}, r.does),
        h('dd', {}, r.keys.map((combo, i) => [
          i ? h('span', { class: 'shortcut-or' }, 'or') : null,
          h('span', { class: 'shortcut-combo' }, combo.map((k) => h('kbd', { class: 'kbd-key' }, k))),
        ])))))));
  const el = h('div', { class: 'dialog shortcuts', 'aria-labelledby': id, tabindex: '-1' },
    h('div', { class: 'dialog-head' }, icon('keyboard', 18), h('h2', { id }, 'Keyboard shortcuts'), close),
    h('div', { class: 'shortcut-groups' }, groups));
  // (The dialog itself takes the keyboard, so nothing looks pressed when it opens; Tab reaches Close.)
  const modal = openModal(el, { onClose: () => { shown = null; }, initialFocus: el });
  close.addEventListener('click', () => modal.close());
  el.addEventListener('keydown', (e) => {
    if (e.key === '/' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); modal.close(); }
  });
  shown = modal;
}
