// Settings → Tools → Google (Oracle 3.6): the owner's Google account and Google Maps key. The words
// and the decisions are in ui/googlestate.js (unit-tested); this module draws.
//
// Everything here is for the PC itself (access.js); another device reads how it stands. The key and
// the file go to the PC once and never come back: GET /api/google/status holds no secret.
import { api } from '../api.js';
import { h } from './dom.js';
import { state } from './store.js';
import { toast } from './toasts.js';
import { confirmDialog } from './overlay.js';
import { onPC } from './access.js';
import { linkedHome } from './livestate.js';
import { googleSupported, PRODUCTS, LINKS, POLL_MS, MAX_CLIENT_BYTES, T, stage, accountView, productText, usageLine, pageUrl } from './googlestate.js';

/**
 * The group for Settings → Tools, or null on a PC without it. `kit` is the page's own building
 * blocks: row, group, settingSwitch, pcOnlyNote, hostWord.
 */
export function googleSettings(ctx, kit) {
  if (!googleSupported(state.status)) return null;
  const pc = onPC(state.auth);
  const host = kit.hostWord();
  const home = linkedHome(state.status);
  let st = {}; // GET /api/google/status
  let url = ''; // Google's page of the sign-in that is under way
  let timer = 0;
  let gone = false;

  const button = (label, cls, key, onClick) => {
    const b = h('button', { type: 'button', class: `btn ${cls} btn-sm`, 'data-focus-key': key }, label);
    b.addEventListener('click', () => onClick(b));
    return b;
  };
  const link = (text, href) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, text);

  const dot = h('span', { class: 'dot', 'aria-hidden': 'true' });
  const line = h('span', {});
  const stateLine = h('div', { class: 'row-desc machine-state live-place', role: 'status' }, dot, line);
  const pageLine = h('div', { class: 'row-desc', hidden: true });
  const steps = pc ? h('ol', { class: 'row-desc google-steps' }, T.steps.map((s) => h('li', {}, s))) : null;

  async function send(b, path, body) {
    if (b.getAttribute('aria-disabled') === 'true') return false;
    b.setAttribute('aria-disabled', 'true');
    try {
      const got = await api.post(path, body);
      url = pageUrl(got?.url);
      show(got);
      return true;
    } catch (err) {
      toast(err.message, { kind: 'error' });
      return false;
    } finally {
      b.removeAttribute('aria-disabled');
    }
  }

  // -- the account --------------------------------------------------------------------------------
  const file = pc ? h('input', { type: 'file', accept: '.json,application/json', hidden: true, 'aria-label': T.choose }) : null;
  const guide = pc ? h('a', { class: 'btn btn-secondary btn-sm', href: LINKS.guide, target: '_blank', rel: 'noopener noreferrer' }, T.guide) : null;
  const choose = pc ? button(T.choose, 'btn-secondary', 'google-file', () => file.click()) : null;
  const signIn = pc ? button(T.signIn, 'btn-primary', 'google-signin', (b) => send(b, '/api/google/signin', {})) : null;
  const signOut = pc ? button(T.signOut, 'btn-secondary', 'google-signout', async (b) => {
    if (await confirmDialog({ title: T.signOutAsk[0], message: T.signOutAsk[1], confirm: T.signOut })) send(b, '/api/google/signout', {});
  }) : null;
  file?.addEventListener('change', async () => {
    const f = file.files?.[0];
    file.value = '';
    if (!f) return;
    // (a file far too large to be the right one is not read; the PC then says what is expected)
    send(choose, '/api/google/client', { client: f.size <= MAX_CLIENT_BYTES ? await f.text() : '' });
  });

  // -- the products -------------------------------------------------------------------------------
  const products = PRODUCTS.map((p) => {
    const desc = h('div', { class: 'row-desc' }, p.desc);
    const onWords = pc ? null : h('span', { class: 'row-value' });
    return { p, desc, onWords, row: kit.row({ label: p.label, desc, control: pc ? kit.settingSwitch(p.setting, p.label) : onWords }) };
  });

  // -- Google Maps --------------------------------------------------------------------------------
  const mapsText = h('div', { class: 'row-desc' });
  const mapsUsed = h('div', { class: 'row-desc' });
  const box = pc ? h('input', { class: 'input mono', type: 'password', placeholder: T.mapsHint, maxlength: '200', 'aria-labelledby': 'set-google-maps', spellcheck: 'false', autocomplete: 'off' }) : null;
  const saveKey = pc ? button(T.mapsSave, 'btn-secondary', 'google-maps-save', async (b) => {
    if (box.value.trim() && await send(b, '/api/google/maps', { key: box.value.trim() })) box.value = '';
  }) : null;
  const removeKey = pc ? button(T.mapsRemove, 'btn-secondary', 'google-maps-remove', (b) => send(b, '/api/google/maps', { key: '' })) : null;
  box?.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); saveKey.click(); } });

  function paint() {
    const at = stage(st);
    const view = accountView(st);
    dot.className = `dot ${view.dot}`.trim();
    line.textContent = view.text;
    pageLine.hidden = !(at === 'waiting' && url);
    pageLine.replaceChildren(...(pageLine.hidden ? [] : [link(T.openPage, url)]));
    for (const { p, desc, onWords, row } of products) {
      row.hidden = at !== 'in';
      desc.textContent = productText(st, p);
      if (onWords) onWords.textContent = state.settings?.[p.setting] === true ? 'On' : 'Off';
    }
    const kept = st.mapsKey === true;
    mapsText.textContent = kept ? T.mapsKept : T.mapsDesc;
    mapsUsed.textContent = usageLine(st);
    mapsUsed.hidden = !kept;
    if (!pc) return;
    steps.hidden = at === 'in';
    guide.hidden = at === 'in';
    choose.textContent = at === 'none' ? T.choose : T.other;
    choose.hidden = at === 'in' && !st.problem;
    signIn.hidden = at === 'none' || (at === 'in' && PRODUCTS.every((p) => st.allowed?.[p.id] === true));
    signIn.textContent = at === 'client' ? T.signIn : T.again;
    signOut.hidden = at !== 'in';
    box.hidden = kept;
    saveKey.hidden = kept;
    removeKey.hidden = !kept;
  }

  function show(got) {
    if (gone) return;
    st = got && typeof got === 'object' ? got : {};
    paint();
    clearTimeout(timer);
    if (stage(st) === 'waiting') timer = setTimeout(load, POLL_MS);
  }
  async function load() {
    try {
      show(await api.get('/api/google/status'));
    } catch {
      clearTimeout(timer);
      if (!gone && stage(st) === 'waiting') timer = setTimeout(load, POLL_MS * 4);
    }
  }

  const section = kit.group(T.heading, [
    kit.row({ label: T.account, desc: h('div', {}, h('div', { class: 'row-desc' }, T.intro), stateLine, pageLine, steps,
      pc ? h('div', { class: 'google-buttons' }, guide, choose, signIn, signOut, file) : null) }),
    ...products.map((x) => x.row),
    kit.row({ label: T.maps, id: 'set-google-maps', desc: h('div', {}, mapsText, mapsUsed, pc ? h('div', { class: 'google-buttons' }, saveKey, removeKey) : null), control: box, cls: box ? 'wrap-control google-key' : '' }),
    home ? h('div', { class: 'row' }, h('div', { class: 'row-text' }, h('div', { class: 'row-desc live-linked' }, T.linked(home)))) : null,
  ], { note: pc ? T.privacy(host) : undefined });
  section.classList.add('google-group');
  section.append(h('p', { class: 'group-note' }, T.needs));
  if (!pc) section.append(kit.pcOnlyNote(T.pcOnly(host)));

  ctx.watch('settings', () => {
    for (const { p, row } of products) row.querySelector('.switch')?.setAttribute('aria-checked', String(state.settings?.[p.setting] === true));
    paint();
  });
  ctx.cleanup(() => { gone = true; clearTimeout(timer); });
  paint();
  load();
  return section;
}
