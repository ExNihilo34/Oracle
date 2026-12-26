// The link check (Oracle 3.10, from the native Windows app): a link in a reply says where it really
// goes before it opens. A model chooses a link's words, and they can name another place than the
// address does. A site the person trusts opens at once from then on (kept in this browser).
import { h, storage } from './dom.js';
import { openModal } from './overlay.js';
import { doubt, outside } from './shownrequest.js';

const KEY = 'linkSites';
const MAX_SITES = 200;

const trusted = () => {
  try {
    const list = JSON.parse(storage(KEY) || '[]');
    return Array.isArray(list) ? list.filter((x) => typeof x === 'string') : [];
  } catch { return []; }
};
const open = (href) => window.open(href, '_blank', 'noopener,noreferrer');

/** Take over the opening of an address. False when it is none to check: the browser does as always. */
export function openChecked(raw) {
  const to = outside(raw);
  if (!to) return false;
  const warning = doubt(to);
  if (!warning && trusted().includes(to.host)) { open(to.href); return true; }
  const id = 'link-check-title';
  const button = (label, cls, then) => {
    const b = h('button', { type: 'button', class: `btn ${cls}` }, label);
    b.addEventListener('click', () => { modal.close(); then?.(); });
    return b;
  };
  const go = button('Open', 'btn-primary', () => open(to.href));
  const always = warning ? null : button('Always open this site', 'btn-secondary', () => {
    storage(KEY, JSON.stringify([...trusted().filter((x) => x !== to.host), to.host].slice(-MAX_SITES)));
    open(to.href);
  });
  const modal = openModal(h('div', { class: 'dialog link-check', 'aria-labelledby': id, role: 'alertdialog' },
    h('h2', { id }, 'Open in your browser?'),
    h('p', { class: 'link-check-host' }, to.host),
    h('p', { class: 'link-check-address' }, to.href),
    warning ? h('p', { class: 'link-check-warning' }, warning) : null,
    h('div', { class: 'dialog-actions' }, button('Cancel', 'btn-secondary'), always, go)), { initialFocus: go });
  return true;
}
