// Toasts: short messages at the bottom centre of the main column. In a conversation they sit just
// above the composer (and follow it when it grows); on the new-chat screen, where the composer is in
// the middle of the page, they sit at the bottom of the window so they never cover the greeting.
// While a dialog is open they move to the bottom centre of the window, clear of the dialog, and
// above a sheet that came up from the bottom.
import { h, icon, isPhone } from './dom.js';

let box = null;
let observed = null;
let observer = null;
let overlayWatch = null;
const ICONS = { success: 'check', error: 'alert', warning: 'warning', info: 'info' };

function place() {
  if (!box) return;
  const root = document.getElementById('overlay');
  const overlay = root.getBoundingClientRect();
  const modal = !!root.querySelector(':scope > .dialog-scrim, :scope > .sheet-scrim');
  const main = modal ? null : document.querySelector('.app .main:not(.skel-main)');
  const dock = main?.querySelector('.dock');
  const m = main?.getBoundingClientRect();
  const visible = m && m.width > 0;
  const cx = visible ? m.left + m.width / 2 : overlay.width / 2;
  box.style.left = `${cx}px`;
  box.style.bottom = 'calc(24px + env(safe-area-inset-bottom, 0px))';
  // Above the composer, unless the composer is centred on the new-chat screen (desktop).
  const centred = main?.classList.contains('is-empty') && !isPhone();
  if (visible && dock && !centred) {
    const d = dock.getBoundingClientRect();
    if (d.height > 0) box.style.bottom = `${Math.max(16, overlay.bottom - d.top + 8)}px`;
  }
  // A sheet from the bottom (on a phone) keeps its buttons clear: the toast sits just above it.
  // (Its height, not its box on screen: it may still be sliding up.)
  const sheet = root.querySelector(':scope > .sheet');
  if (sheet && sheet.offsetHeight > 0 && sheet.offsetHeight < overlay.height - 120) box.style.bottom = `${sheet.offsetHeight + 8}px`;
  watchDock(dock);
}

/** Re-place the toasts whenever the composer changes size (more lines, an image preview). */
function watchDock(dock) {
  if (!dock || dock === observed || typeof ResizeObserver === 'undefined') return;
  observer?.disconnect();
  observed = dock;
  observer = new ResizeObserver(() => { if (box?.childElementCount) place(); });
  observer.observe(dock);
  // The empty / conversation switch changes where toasts belong without resizing the dock.
  const main = dock.closest('.main');
  if (main) new MutationObserver(() => { if (box?.childElementCount) place(); }).observe(main, { attributes: true, attributeFilter: ['class'] });
}

/**
 * toast('Switched to Qwen 3.6 35B', {kind: 'success'})
 * toast('Chat deleted', {action: {label: 'Undo', onClick, focus: true}, duration: 10000})
 * toast('Reminder: call the dentist', {sticky: true, action: [{label: 'Open chat', onClick}, {label: 'Got it', onClick}]})
 * action.focus puts keyboard focus on the action button; when the toast goes, focus returns to
 * the message box. action may be a list (the buttons in order). sticky: it stays until one of its
 * buttons is pressed, and no newer toast pushes it out. key: what makes this toast the same as
 * one that is showing (default: the same text); two toasts with different keys both show, even
 * with the same words.
 */
export function toast(text, { kind = 'info', duration = 4000, action = null, sticky = false, key = '' } = {}) {
  if (!box) {
    box = h('div', { class: 'toasts', role: 'status', 'aria-live': 'polite' });
    const root = document.getElementById('overlay');
    root.appendChild(box);
    window.addEventListener('resize', place);
    // A dialog opening or closing changes where toasts belong.
    overlayWatch = new MutationObserver(() => { if (box?.childElementCount) place(); });
    overlayWatch.observe(root, { childList: true });
  }
  place();
  // Same text already showing: just extend it.
  const actions = (Array.isArray(action) ? action : [action]).filter(Boolean);
  for (const t of box.children) {
    if (t.classList.contains('is-leaving')) continue; // (on its way out: a new one takes its place)
    const same = key || t.dataset.key ? (t.dataset.key || '') === key : t.dataset.text === text && (!actions.length || sticky);
    if (same) {
      t._restart?.();
      return t;
    }
  }
  const el = h('div', { class: `toast ${kind}${actions.length ? ' has-action' : ''}`, 'data-text': text, 'data-key': key || null },
    icon(ICONS[kind] || 'info', 16), h('span', { class: 'toast-text' }, text));
  let timer;
  const leave = () => {
    clearTimeout(timer);
    const hadFocus = el.contains(document.activeElement);
    el.classList.add('is-leaving');
    setTimeout(() => {
      el.remove();
      // Don't leave the keyboard on a button that no longer exists.
      if (hadFocus && (!document.activeElement || document.activeElement === document.body)) {
        document.dispatchEvent(new CustomEvent('oracle:focus-composer'));
      }
    }, 180);
  };
  let actionBtn = null;
  for (const a of actions) {
    const btn = h('button', { type: 'button', class: 'toast-action' }, a.label);
    if (a.focus && !actionBtn) actionBtn = btn;
    btn.addEventListener('click', () => {
      leave();
      a.onClick?.();
    });
    // The key that confirmed the step before (Enter, held a moment too long) must not press this.
    btn.addEventListener('keydown', (e) => { if (e.repeat) e.preventDefault(); });
    el.appendChild(btn);
  }
  box.appendChild(el);
  if (actionBtn) requestAnimationFrame(() => { if (actionBtn.isConnected) actionBtn.focus({ preventScroll: true }); });
  el._sticky = sticky;
  // (A toast that stays is never pushed out by newer ones: its buttons are the only way it
  // goes, so what they do is never skipped. The oldest passing one goes; when there is none,
  // one more toast than usual shows for a moment.)
  while (box.children.length > 3) {
    const oldest = [...box.children].find((t) => !t._sticky && t !== el);
    if (!oldest) break;
    oldest.remove();
  }
  el._restart = () => {
    clearTimeout(timer);
    if (!sticky) timer = setTimeout(leave, duration);
  };
  el._dismiss = leave;
  // Pausing on hover would let an Undo outlive the moment it acts on; plain toasts may pause.
  if (!actions.length) {
    el.addEventListener('pointerenter', () => clearTimeout(timer));
    el.addEventListener('pointerleave', () => el._restart());
  }
  el._restart();
  return el;
}
