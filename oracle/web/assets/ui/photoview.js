// A photo of a message, large (Oracle 3.11): opened by clicking it in the message box or in a sent
// message. Esc, the X and a click beside the photo close it; ← and → go through the others.
import { h, iconButton, announce } from './dom.js';
import { openModal } from './overlay.js';
import { photosOf, photoName } from './photostate.js';

/** images: data: URLs; at: which one first. */
export function openPhoto(images, at = 0) {
  const list = photosOf(images);
  if (!list.length) return null;
  let i = Math.min(Math.max(0, at), list.length - 1);
  const img = h('img', { class: 'photo-view-img' });
  const count = h('span', { class: 'photo-view-count' });
  const save = iconButton('download', 'Save photo', { tip: 'Save photo' });
  const close = iconButton('x', 'Close', { tip: 'Close' });
  const prev = iconButton('chevronLeft', 'Previous photo', { cls: 'photo-view-prev' });
  const next = iconButton('chevronRight', 'Next photo', { cls: 'photo-view-next' });
  const several = list.length > 1;
  const el = h('div', { class: 'photo-view', 'aria-label': 'Photo' },
    h('div', { class: 'photo-view-bar' }, count, save, close), img, several ? prev : null, several ? next : null);

  function show(to, say = true) {
    i = (to + list.length) % list.length;
    img.src = list[i];
    img.alt = several ? `Photo ${i + 1} of ${list.length}` : 'Photo';
    count.textContent = several ? `${i + 1} / ${list.length}` : '';
    if (say) announce(img.alt);
  }
  show(i, false);
  const modal = openModal(el, { initialFocus: close, scrimClass: 'dialog-scrim photo-scrim' });
  close.addEventListener('click', () => modal.requestClose());
  el.addEventListener('click', (e) => { if (e.target === el) modal.requestClose(); });
  prev.addEventListener('click', () => show(i - 1));
  next.addEventListener('click', () => show(i + 1));
  el.addEventListener('keydown', (e) => {
    if (!several || (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight')) return;
    e.preventDefault();
    show(i + (e.key === 'ArrowRight' ? 1 : -1));
  });
  save.addEventListener('click', () => {
    const a = h('a', { href: list[i], download: photoName(list[i], i + 1) });
    document.body.appendChild(a);
    a.click();
    a.remove();
  });
  return modal;
}
