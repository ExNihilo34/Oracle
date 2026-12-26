// All documents (Oracle 3.10, from the native Windows app): everything replies made (artifacts), of
// every chat, in one list with a search box. Opened from the quick jump. A project's own page
// still has its library.
import { api } from '../api.js';
import { h, icon, iconButton, timeAgo } from './dom.js';
import { openModal } from './overlay.js';
import { artifactPanel } from './artifacts.js';
import { artifactIcon, describeArtifact } from './artifactparse.js';

const ICONS = { page: 'globe', image: 'image', doc: 'fileText', code: 'code' };
const T = Object.freeze({
  title: 'All documents',
  search: 'Search documents',
  none: 'Pages, documents and code that replies make show up here.',
  nothing: (q) => `Nothing matches “${q}”.`,
});
const str = (v) => (typeof v === 'string' ? v : '');

/** The documents whose title or chat has every word of q, newest first. */
export function matching(items, q) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  return items.filter((a) => a && typeof a.id === 'string')
    .filter((a) => { const text = `${str(a.title)} ${str(a.chatTitle)}`.toLowerCase(); return words.every((w) => text.includes(w)); })
    .sort((a, b) => str(b.updatedAt).localeCompare(str(a.updatedAt)));
}

export function openDocuments() {
  const input = h('input', { class: 'input', type: 'search', placeholder: T.search, 'aria-label': T.search, autocomplete: 'off', spellcheck: 'false' });
  const list = h('div', { class: 'file-list docs-list scroll', role: 'list' }, h('span', { class: 'skeleton-line', style: { width: '70%' } }));
  const close = iconButton('x', 'Close', { cls: 'sm dialog-close' });
  const el = h('div', { class: 'dialog docs-dialog', 'aria-label': T.title }, h('div', { class: 'dialog-head' }, h('h2', {}, T.title), close), input, list);
  const modal = openModal(el, { initialFocus: input });
  close.addEventListener('click', () => modal.close());
  let items = null;
  const draw = () => {
    if (!items) return;
    const q = input.value.trim();
    const found = matching(items, q);
    list.replaceChildren(...found.map((a) => {
      const b = h('button', { type: 'button', class: 'file-row lib-row', 'data-id': a.id }, icon(ICONS[artifactIcon(a.kind)] || 'code', 16, 'file-icon'),
        h('span', { class: 'file-main' }, h('span', { class: 'file-name' }, str(a.title).trim() || 'Untitled'),
          h('span', { class: 'file-sub' }, [describeArtifact(a), str(a.chatTitle) ? `from “${a.chatTitle}”` : '', a.updatedAt ? timeAgo(a.updatedAt) : ''].filter(Boolean).join(' · '))));
      b.addEventListener('click', () => { modal.close(); artifactPanel()?.openKept(a); });
      return h('div', { role: 'listitem' }, b);
    }));
    if (!found.length) list.append(h('p', { class: 'box-help' }, items.length ? T.nothing(q) : T.none));
  };
  input.addEventListener('input', draw);
  api.get('/api/artifacts').then((got) => { items = Array.isArray(got?.artifacts) ? got.artifacts : []; draw(); })
    .catch((err) => list.replaceChildren(h('p', { class: 'box-help' }, err.message)));
}
