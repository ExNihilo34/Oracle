// The Council button of the message box (left of the Thinking button) and its menu: Off and the six
// styles for the open chat, the seats of the chosen style, and a way to Settings → Council where
// the seats and their models are chosen. A popover above the button on the PC, the bottom sheet on
// a phone. Words and rules: ui/council.js.
import { h, icon, keepFocus, isPhone, coarsePointer } from './dom.js';
import { state, on, navigate } from './store.js';
import { openPopover, closePopover, menuKeys } from './overlay.js';
import { toast } from './toasts.js';
import { linkedHome } from './livestate.js';
import { T, STYLES, councilShown, styleWords, chatStyle, setStyle, lineupLine } from './council.js';

/** The button for the composer bar. Returns {el, update()}. */
export function councilButton() {
  const label = h('span', { class: 'council-btn-label' });
  const el = h('button', { type: 'button', class: 'council-btn', 'aria-haspopup': 'menu', 'aria-expanded': 'false' },
    icon('council', 16), label);
  let key = '';

  function update() {
    const shown = councilShown();
    el.hidden = !shown;
    if (!shown) return;
    const style = chatStyle();
    if (style === key) return;
    key = style;
    const on = style !== 'off';
    const word = styleWords(style).label;
    label.textContent = on ? word : '';
    label.hidden = !on;
    el.classList.toggle('is-set', on);
    el.setAttribute('aria-label', on ? `Council: ${word}. Change` : 'Council: Off. Let several models answer together');
    el.dataset.tip = on ? `Council: ${word}` : T.tip;
  }

  el.addEventListener('click', () => openCouncilMenu(el));
  on('status settings chat draftCouncil', update);
  update();
  return { el, update };
}

/** Open the menu above the button. */
export function openCouncilMenu(anchor) {
  const asSheet = isPhone() || coarsePointer();
  const list = h('div', { class: 'menu council-menu', role: 'menu', 'aria-label': T.title });

  function render() {
    const current = chatStyle();
    const rows = [];
    // The way to the seats and their models: beside the menu's heading on the PC, at the end of
    // the sheet on a phone (whose title is the sheet's own).
    const link = h('button', { type: 'button', class: 'link-btn council-seats-link', 'data-menu-item': '', 'data-focus-key': 'council-seats' },
      T.seatsLink, icon('chevronRight', 14));
    link.addEventListener('click', () => {
      closePopover();
      navigate(`#/settings/council/${current === 'off' ? 'merge' : current}`);
    });
    if (!asSheet) rows.push(h('div', { class: 'menu-heading council-heading', role: 'presentation' }, h('span', {}, T.title), link));
    for (const style of STYLES) {
      const words = styleWords(style);
      const checked = style === current;
      const row = h('button', {
        type: 'button', class: 'menu-item council-row', role: 'menuitemradio', 'aria-checked': String(checked),
        'data-focus-key': `council-${style}`, 'data-style': style,
      }, h('span', { class: 'tool-text' }, h('span', { class: 'tool-label' }, words.label), h('span', { class: 'tool-help' }, words.short)),
      checked ? icon('check', 16, 'menu-check') : h('span', { class: 'effort-check-space', 'aria-hidden': 'true' }));
      row.addEventListener('click', async () => {
        const saving = style !== chatStyle() ? setStyle(style, { onError: (message) => toast(message, { kind: 'error' }) }) : null;
        closePopover();
        await saving;
      });
      rows.push(row);
      if (style === 'off') rows.push(h('div', { class: 'menu-sep', role: 'separator' }));
    }
    // Another machine's chats: that machine answers with its own seats, not with the ones here.
    const home = linkedHome(state.status);
    const seats = home ? (current === 'off' ? '' : T.elsewhere(home)) : lineupLine(state.settings, current);
    rows.push(h('div', { class: 'council-foot' }, seats ? h('p', { class: 'council-seats' }, seats) : null,
      h('p', { class: 'council-note' }, T.footnote), asSheet ? link : null));
    list.replaceChildren(...rows);
    pop?.reposition();
  }

  list.addEventListener('keydown', (e) => menuKeys(e, list));
  let pop = null;
  const off = on('chat status settings draftCouncil', () => keepFocus(list, render));
  render();
  pop = openPopover(anchor, list, {
    placement: 'top-end', width: 320, label: T.title, title: T.title, className: 'council-pop', role: 'presentation',
    onClose: off,
  });
  requestAnimationFrame(() => {
    const target = list.querySelector('.menu-item[aria-checked="true"]') || list.querySelector('.menu-item, [data-menu-item]');
    target?.focus({ preventScroll: true });
  });
  return pop;
}
