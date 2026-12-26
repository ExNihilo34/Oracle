// The separate search (Oracle 3.10, from the native Windows app's Parallel search): look something up
// while a reply is being written or Oracle uses the screen. It never goes through a model, and
// neither the words nor the results are kept or put into a chat.
import { api } from '../api.js';
import { h, icon } from './dom.js';
import { openModal } from './overlay.js';
import { openChecked } from './linkcheck.js';
import { secretValues } from './shownrequest.js';
import { state } from './store.js';

export const MAX = 150;
const T = {
  title: 'Separate search',
  about: 'Looks something up without a model and outside your chats. A search service receives the words you type. Closing this forgets them.',
  none: 'Nothing found. Try other words.',
  limited: 'Only news and Wikipedia answered this time.',
  secret: 'That looks like a key or password, so it isn’t sent.',
};

export const searchSupported = () => Array.isArray(state.status?.features) && state.status.features.includes('separateSearch');

export function openSeparateSearch() {
  const id = 'separate-search-title';
  const input = h('input', { class: 'input', type: 'search', maxlength: String(MAX), autocomplete: 'off', 'aria-label': 'Search words', placeholder: 'Search the web' });
  const go = h('button', { type: 'submit', class: 'btn btn-primary' }, 'Search');
  const line = h('p', { class: 'sep-search-line', 'aria-live': 'polite' }, T.about);
  const list = h('div', { class: 'sep-search-results', role: 'list' });
  const close = h('button', { type: 'button', class: 'btn btn-secondary' }, 'Close');
  const form = h('form', { class: 'dialog sep-search', 'aria-labelledby': id },
    h('h2', { id }, T.title), h('div', { class: 'sep-search-row' }, input, go), line, list,
    h('div', { class: 'dialog-actions' }, close));
  let turn = 0;
  const modal = openModal(form, { initialFocus: input, onClose: () => { turn = -1; } });
  close.addEventListener('click', () => modal.close());
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const query = input.value.trim();
    if (!query || go.disabled) return;
    list.replaceChildren();
    if (secretValues(query).length) { line.textContent = T.secret; return; }
    const mine = ++turn;
    go.disabled = true;
    line.textContent = 'Searching…';
    try {
      const got = await api.post('/api/web/search', { query });
      if (turn !== mine) return;
      const hits = Array.isArray(got.results) ? got.results : [];
      line.textContent = hits.length ? `From ${got.provider}.${got.limited ? ` ${T.limited}` : ''}` : T.none;
      list.replaceChildren(...hits.map((r) => {
        const a = h('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer' }, r.title || r.site);
        a.addEventListener('click', (ev) => { if (openChecked(a.href)) ev.preventDefault(); });
        return h('div', { class: 'sep-search-hit', role: 'listitem' }, h('div', { class: 'sep-search-site' }, icon('globe', 14), r.site), a, r.snippet ? h('p', {}, r.snippet) : null);
      }));
    } catch (err) {
      if (turn === mine) line.textContent = err.message || 'The search didn’t work.';
    } finally {
      go.disabled = false;
    }
  });
}
