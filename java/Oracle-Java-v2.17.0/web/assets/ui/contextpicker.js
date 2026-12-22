// The Context button of the message box (left of Council and Thinking) and its menu: Auto, 4K ... 256K, Max
// for the current model. A popover above the button on the PC, the bottom sheet on a phone.
// Choosing a size reloads the model (a toast says so, and another when it is ready or if it
// couldn't load). Words and rules: ui/context.js.
import { h, icon, keepFocus, isPhone, coarsePointer } from './dom.js';
import { state, on } from './store.js';
import { openPopover, closePopover, menuKeys } from './overlay.js';
import { toast } from './toasts.js';
import { addToolRow } from './toolsmenu.js';
import {
  T, contextSupported, modelContext, buttonLabel, buttonTip, choices, checkedValue, setContext, changedLine,
  failedLine, choiceLabel, shortSize,
} from './context.js';

let watching = null; // {id, value, sawLoading} while a change waits for the model to load again

function watchReload() {
  const ctx = modelContext();
  const w = watching;
  if (!w || ctx.id !== w.id) { watching = null; return; }
  if (ctx.state === 'loading' || ctx.state === 'unloaded') w.sawLoading = true;
  if (!w.sawLoading) return;
  if (ctx.state === 'loaded') {
    watching = null;
    const size = ctx.live ? shortSize(ctx.live) : choiceLabel(w.value);
    toast(`${ctx.name || 'The model'} is ready with a context size of ${size}.`, { kind: 'success' });
  } else if (ctx.state === 'failed') {
    watching = null;
    toast(failedLine(ctx), { kind: 'error', duration: 8000 });
  }
}

/** The button for the composer bar. Returns {el, update()}. */
export function contextButton() {
  const label = h('span', { class: 'context-btn-label' });
  const el = h('button', { type: 'button', class: 'context-btn', 'aria-haspopup': 'menu', 'aria-expanded': 'false' },
    icon('context', 16), label);
  let key = '';

  function update() {
    const ctx = modelContext();
    const shown = contextSupported() && !!ctx.id;
    el.hidden = !shown;
    if (!shown) return;
    const k = `${ctx.id}|${ctx.setting}|${ctx.max}|${ctx.live}|${ctx.state}`;
    if (k === key) return;
    key = k;
    label.textContent = buttonLabel(ctx);
    el.classList.toggle('is-set', ctx.setting !== 0);
    const tip = buttonTip(ctx);
    el.setAttribute('aria-label', `${tip}. Change`);
    el.dataset.tip = tip;
  }

  el.addEventListener('click', () => openContextMenu(el));
  on('status', () => { update(); watchReload(); });
  update();
  return { el, update };
}

/** Open the menu above the button. */
export function openContextMenu(anchor) {
  const asSheet = isPhone() || coarsePointer();
  const list = h('div', { class: 'menu context-menu', role: 'menu', 'aria-label': T.title });

  function render() {
    const ctx = modelContext();
    const current = checkedValue(ctx);
    const rows = [];
    if (!asSheet) rows.push(h('div', { class: 'menu-heading', role: 'presentation' }, ctx.name ? `${T.title} · ${ctx.name}` : T.title));
    for (const c of choices(ctx)) {
      const checked = c.value === current;
      const row = h('button', {
        type: 'button', class: 'menu-item context-row', role: 'menuitemradio', 'aria-checked': String(checked),
        'data-focus-key': `context-${c.value}`,
      }, h('span', { class: 'tool-text' }, h('span', { class: 'tool-label' }, c.label), h('span', { class: 'tool-help' }, c.help)),
      checked ? icon('check', 16, 'menu-check') : h('span', { class: 'context-check-space', 'aria-hidden': 'true' }));
      row.addEventListener('click', async () => {
        closePopover();
        if (checked) return;
        const before = modelContext();
        const res = await setContext(c.value, { onError: (message) => toast(message, { kind: 'error' }) });
        if (!res.ok) return;
        toast(changedLine(c.value, before, res.notice), { kind: 'info' });
        if (['loaded', 'loading', 'sleeping'].includes(before.state)) watching = { id: before.id, value: c.value, sawLoading: false };
      });
      rows.push(row);
    }
    const busy = !!state.chat?.generating;
    rows.push(h('div', { class: 'context-note' }, busy ? T.footnoteBusy : T.footnote));
    list.replaceChildren(...rows);
    pop?.reposition();
  }

  list.addEventListener('keydown', (e) => menuKeys(e, list));
  let pop = null;
  const off = on('status chat', () => keepFocus(list, render));
  render();
  pop = openPopover(anchor, list, {
    placement: 'top-end', width: 300, label: T.title, title: T.title, className: 'context-pop', role: 'presentation',
    onClose: off,
  });
  requestAnimationFrame(() => {
    const target = list.querySelector('.menu-item[aria-checked="true"]') || list.querySelector('.menu-item');
    target?.focus({ preventScroll: true });
  });
  return pop;
}


// On a phone (< 480 px) the message box has no room for the button: the "+" menu has a row
// instead, which opens the same menu (as a bottom sheet).
const NARROW = '(max-width: 479px)';
addToolRow(({ close }) => {
  const ctx = modelContext();
  if (!contextSupported() || !ctx.id || typeof matchMedia !== 'function' || !matchMedia(NARROW).matches) return null;
  const row = h('button', { type: 'button', class: 'menu-item', role: 'menuitem', 'data-focus-key': 'tool-context' },
    icon('context', 18), h('span', { class: 'tool-text' }, h('span', { class: 'tool-label' }, T.title), h('span', { class: 'tool-help' }, buttonTip(ctx).replace(/^Context: /, ''))));
  row.addEventListener('click', () => {
    const anchor = document.querySelector('.composer .attach-btn') || row;
    close();
    openContextMenu(anchor);
  });
  return row;
});
