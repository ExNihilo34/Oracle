// Quick jump (Oracle 3.0): Ctrl+K (⌘K on a Mac) opens one search box for everything: chats by
// name and by the words inside them (the PC's search, as in the sidebar), projects, actions
// (new chat, download this chat, copy the last reply, ...), models to switch to, and every page
// of Settings. Arrow keys move, Enter opens, Esc closes. With nothing typed it lists the most
// recent chats and the common actions. How matches are ordered: ui/paletterank.js.
import { openSeparateSearch, searchSupported } from './separatesearch.js';
import { api } from '../api.js';
import { h, icon, kbd, isPhone, timeAgo, copyText, fitInfo } from './dom.js';
import { state, navigate } from './store.js';
import { openModal } from './overlay.js';
import { toast } from './toasts.js';
import { chatTitle, setStarred } from './chatops.js';
import { plainChats, inSidebar } from './threadstate.js';
import { projectsSupported, projectName } from './projectops.js';
import { ownSupported, searchable, SEARCH_DELAY_MS } from './ownstate.js';
import { sortedModels, selectModel, machineOf } from './modelpicker.js';
import { TABS } from './settings.js';
import { rank } from './paletterank.js';
import { downloadChat } from './exportchat.js';
import { openPermissions, hasApprovals } from './approvals.js';
import { hasFolders } from './workfolders.js';
import { openMemory } from './memory.js';
import { openDocuments } from './documents.js';
import { monitorSupported } from './monitorstate.js';
import { temporarySupported } from './temporary.js';

export const PALETTE_T = Object.freeze({
  title: 'Quick jump',
  placeholder: 'Search chats, projects and actions',
  now: 'Going on now',
  asks: 'Needs your answer',
  writing: 'Writing a reply',
  recent: 'Recent chats',
  chats: 'Chats',
  inText: 'Found in your chats',
  projects: 'Projects',
  actions: 'Actions',
  models: 'Models',
  settings: 'Settings',
  searching: 'Looking inside your chats…',
  nothing: (q) => `Nothing matches “${q}”.`,
  copied: 'Copied the last reply.',
  noReply: 'This chat has no reply to copy yet.',
  current: 'In use',
});

const LIMITS = { recent: 6, chats: 6, inText: 5, projects: 4, actions: 6, models: 5, settings: 5 };

let open = null; // {modal, ...} while the quick jump is shown

export const paletteOpen = () => !!open;

/**
 * Open the quick jump. ctx: what only the app's frame can do (`frame` in app.js): newChat(),
 * temporaryChat(), toggleSidebar(), toggleMonitor(), shortcuts(), question(), and box(), the message box.
 */
export function openPalette(ctx) {
  if (open) { open.input.focus(); open.input.select(); return; }
  const listId = `pal-${Math.random().toString(36).slice(2, 8)}`;
  const input = h('input', {
    class: 'palette-input', type: 'text', placeholder: PALETTE_T.placeholder, autocomplete: 'off', spellcheck: 'false',
    role: 'combobox', 'aria-expanded': 'true', 'aria-controls': listId, 'aria-autocomplete': 'list', 'aria-label': PALETTE_T.placeholder,
    enterkeyhint: 'go', maxlength: '200',
  });
  const list = h('div', { class: 'palette-list scroll', id: listId, role: 'listbox', 'aria-label': PALETTE_T.title });
  const status = h('div', { class: 'palette-status', 'aria-live': 'polite' });
  const foot = h('div', { class: 'palette-foot', 'aria-hidden': 'true' },
    h('span', {}, h('span', { class: 'kbd-key' }, '↑'), h('span', { class: 'kbd-key' }, '↓'), ' to move'),
    h('span', {}, h('span', { class: 'kbd-key' }, kbd('enter')), ' to open'),
    h('span', {}, h('span', { class: 'kbd-key' }, 'esc'), ' to close'));
  const el = h('div', { class: 'palette', 'aria-label': PALETTE_T.title },
    h('div', { class: 'palette-search' }, icon('search', 18), input),
    list, status, isPhone() ? null : foot);

  let items = []; // the options shown, in order
  let active = 0;
  let found = null; // {q, hits} from the PC's search inside chats
  let searchTimer = 0;
  let seq = 0;

  const modal = openModal(el, {
    scrimClass: 'dialog-scrim palette-scrim',
    initialFocus: input,
    onClose: () => { clearTimeout(searchTimer); open = null; },
  });
  open = { modal, input };
  // (At once, not a frame later: letters typed right after Ctrl+K belong in the box.)
  input.focus({ preventScroll: true });

  function run(item) {
    if (!item) return;
    modal.close();
    try {
      item.run();
    } catch (err) {
      toast(err.message || String(err), { kind: 'error' });
    }
  }

  function setActive(i, { scroll = true } = {}) {
    if (!items.length) { input.removeAttribute('aria-activedescendant'); return; }
    active = (i + items.length) % items.length;
    for (const [n, it] of items.entries()) {
      it.el.classList.toggle('is-active', n === active);
      it.el.setAttribute('aria-selected', String(n === active));
    }
    input.setAttribute('aria-activedescendant', items[active].el.id);
    if (scroll) items[active].el.scrollIntoView({ block: 'nearest' });
  }

  function render() {
    const q = input.value.trim();
    const keep = items[active]?.key;
    const sections = buildSections(q, found, ctx);
    list.replaceChildren();
    items = [];
    sections.forEach((sec, si) => {
      if (!sec.items.length) return;
      const labelId = `${listId}-g${si}`;
      const group = h('div', { role: 'group', 'aria-labelledby': labelId },
        h('div', { class: 'palette-group-label', id: labelId }, sec.label));
      for (const it of sec.items) {
        const optEl = h('div', {
          class: 'palette-item', role: 'option', id: `${listId}-o${items.length}`, 'aria-selected': 'false',
          'data-key': it.key,
        },
        h('span', { class: 'palette-item-icon' }, icon(it.icon || 'chevronRight', 16)),
        h('span', { class: 'palette-item-text' },
          h('span', { class: 'palette-item-label' }, it.label),
          it.meta ? h('span', { class: 'palette-item-meta' }, it.meta) : null),
        it.tag ? h('span', { class: 'palette-item-tag' }, it.tag) : null,
        it.kbd ? h('span', { class: 'kbd' }, it.kbd) : null);
        const index = items.length;
        optEl.addEventListener('pointermove', () => { if (active !== index) setActive(index, { scroll: false }); });
        optEl.addEventListener('mousedown', (e) => e.preventDefault()); // the box keeps the keyboard
        optEl.addEventListener('click', () => run(it));
        items.push({ ...it, el: optEl });
        group.appendChild(optEl);
      }
      list.appendChild(group);
    });
    const looking = !!q && ownSupported(state.status) && searchable(q) && found?.q !== q;
    if (!items.length) {
      list.appendChild(h('div', { class: 'palette-empty' }, looking ? PALETTE_T.searching : PALETTE_T.nothing(q)));
    }
    status.textContent = looking && items.length ? PALETTE_T.searching : '';
    status.hidden = !status.textContent;
    const again = keep ? items.findIndex((it) => it.key === keep) : -1;
    setActive(again >= 0 ? again : 0, { scroll: false });
    if (again < 0) list.scrollTop = 0;
  }

  function searchText() {
    clearTimeout(searchTimer);
    const q = input.value.trim();
    const mine = ++seq;
    if (!ownSupported(state.status) || !searchable(q)) { found = null; return; }
    if (found && found.q === q) return;
    searchTimer = setTimeout(async () => {
      let hits = [];
      try {
        const res = await api.get(`/api/chats/search?q=${encodeURIComponent(q)}`);
        if (Array.isArray(res)) hits = res;
      } catch { /* the names are still searched */ }
      if (mine !== seq || !open) return;
      found = { q, hits };
      render();
    }, SEARCH_DELAY_MS);
  }

  input.addEventListener('input', () => { searchText(); render(); });
  input.addEventListener('keydown', (e) => {
    if (e.isComposing) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive(active + 1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive(active - 1); }
    else if (e.key === 'PageDown') { e.preventDefault(); setActive(Math.min(items.length - 1, active + 5)); }
    else if (e.key === 'PageUp') { e.preventDefault(); setActive(Math.max(0, active - 5)); }
    else if (e.key === 'Enter') { e.preventDefault(); run(items[active]); }
    else if ((e.key === 'k' || e.key === 'K') && (e.ctrlKey || e.metaKey)) { e.preventDefault(); modal.close(); } // the same keys close it
  });
  render();
}

// ---------------------------------------------------------------------------------------------
// What is listed
// ---------------------------------------------------------------------------------------------

function chatItem(c, meta = '') {
  const project = c.projectId ? state.projects.find((p) => p.id === c.projectId) : null;
  return {
    key: `chat:${c.id}`, label: chatTitle(c), icon: c.starred ? 'starFilled' : 'chat',
    meta: meta || [project ? projectName(project) : '', timeAgo(c.updatedAt)].filter(Boolean).join(' · '),
    run: () => navigate(`#/chat/${c.id}`),
  };
}

function lastReply(chat) {
  const msgs = Array.isArray(chat?.messages) ? chat.messages : [];
  for (let i = msgs.length - 1; i >= 0; i--) {
    const m = msgs[i];
    if (m.role === 'assistant' && !m.pending && String(m.content || '').trim()) return m;
  }
  return null;
}

function actionItems(ctx) {
  const chat = state.route.name === 'chat' && state.chat?.id ? state.chat : null;
  const has = (feature) => Array.isArray(state.status?.features) && state.status.features.includes(feature);
  // (A part of the message box on the page: pressed once the quick jump has closed.)
  const box = ctx.box?.() || null;
  const press = (part, item) => (box?.has(part) ? { key: `act:${part}`, ...item, run: () => requestAnimationFrame(() => box.press(part)) } : null);
  const out = [
    { key: 'act:new', label: 'New chat', icon: 'compose', kbd: kbd('mod', 'shift', 'O'), keywords: ['start', 'conversation', 'blank'], suggest: true, run: () => ctx.newChat() },
    projectsSupported() ? { key: 'act:projects', label: 'Go to Projects', icon: 'folder', keywords: ['projects', 'threads'], suggest: true, run: () => navigate('#/projects') } : null,
    chat ? { key: 'act:download', label: 'Download this chat as Markdown', icon: 'download', keywords: ['export', 'save', 'md', 'file'], suggest: true, run: () => downloadChat(chat) } : null,
    chat ? {
      key: 'act:copy', label: 'Copy the last reply', icon: 'copy', keywords: ['clipboard', 'answer', 'response'], suggest: true,
      run: async () => {
        const m = lastReply(chat);
        if (!m) { toast(PALETTE_T.noReply); return; }
        if (await copyText(m.content)) toast(PALETTE_T.copied, { kind: 'success' });
        else toast("Couldn't copy. Select the text and copy it instead.", { kind: 'error' });
      },
    } : null,
    chat ? { key: 'act:star', label: chat.starred ? 'Unstar this chat' : 'Star this chat', icon: chat.starred ? 'starFilled' : 'star', keywords: ['favourite', 'favorite', 'pin'], run: () => setStarred(chat.id, !chat.starred) } : null,
    { key: 'act:temporary', label: 'New temporary chat', icon: 'clock', keywords: ['private', 'incognito', 'unsaved', 'secret'], on: temporarySupported(), run: () => ctx.temporaryChat() },
    { key: 'act:search', label: 'Separate search', icon: 'globe', keywords: ['web', 'parallel', 'look up', 'internet', 'bing', 'google'], on: searchSupported(), run: () => openSeparateSearch() },
    { key: 'act:question', label: 'Go to the question that waits for you', icon: 'question', kbd: kbd('mod', 'shift', 'Y'), keywords: ['answer', 'allow', 'approve', 'permission'], on: state.chats.some((c) => c.asking === true), suggest: true, run: () => { ctx.question(); } },
    { key: 'act:permissions', label: 'What Oracle may do without asking', icon: 'shieldCheck', kbd: kbd('mod', 'shift', 'A'), keywords: ['permissions', 'ask', 'auto', 'bypass', 'allow'], on: hasApprovals(), run: () => openPermissions() },
    { key: 'act:documents', label: 'All documents', icon: 'fileText', keywords: ['artifacts', 'library', 'files', 'pages', 'code'], on: has('artifacts'), run: () => openDocuments() },
    { key: 'act:memory', label: 'What Oracle remembers', icon: 'bookmark', keywords: ['memory', 'notes', 'facts'], on: has('memory'), run: () => openMemory() },
    press('mic', { label: 'Type by voice', icon: 'mic', kbd: kbd('mod', 'shift', 'D'), keywords: ['dictation', 'microphone', 'speak'] }),
    press('talk', { label: 'Talk with Oracle', icon: 'waveform', kbd: kbd('mod', 'shift', 'L'), keywords: ['voice', 'conversation', 'speak'] }),
    press('effort', { label: 'Thinking of this chat', icon: 'thinking', keywords: ['effort', 'reasoning', 'low', 'high'] }),
    press('council', { label: 'Council of this chat', icon: 'council', keywords: ['debate', 'models', 'magi'] }),
    press('context', { label: 'Context size', icon: 'context', keywords: ['tokens', 'memory', 'length'] }),
    press('model', { label: 'Choose a model', icon: 'cube', keywords: ['switch', 'load'] }),
    { key: 'act:folders', label: 'Folders Oracle may use', icon: 'folder', keywords: ['files', 'access', 'share'], on: hasFolders(), run: () => navigate('#/settings/folders') },
    { key: 'act:programs', label: 'Running programs and reminders', icon: 'terminal', keywords: ['reminder', 'commands', 'processes', 'stop'], on: has('commands') || has('ownTools'), run: () => navigate('#/settings/tools') },
    { key: 'act:monitor', label: 'Show or hide the Monitor', icon: 'monitor', kbd: kbd('mod', 'J'), keywords: ['memory', 'graphics', 'processor', 'speed'], on: !isPhone() && monitorSupported(state.status), run: () => ctx.toggleMonitor() },
    { key: 'act:shortcuts', label: 'Keyboard shortcuts', icon: 'keyboard', kbd: kbd('mod', '/'), keywords: ['keys', 'hotkeys', 'help'], suggest: true, run: () => ctx.shortcuts() },
    !isPhone() ? { key: 'act:sidebar', label: state.sidebarCollapsed ? 'Show the sidebar' : 'Hide the sidebar', icon: 'sidebar', kbd: kbd('mod', 'B'), keywords: ['sidebar', 'panel', 'collapse', 'toggle'], run: () => ctx.toggleSidebar() } : null,
    { key: 'act:appearance', label: 'Change text size or chat width', icon: 'appearance', keywords: ['appearance', 'font', 'bigger', 'smaller', 'zoom', 'wide', 'theme'], run: () => navigate('#/settings/appearance') },
  ];
  return out.filter((x) => x && x.on !== false);
}

function modelItems() {
  const current = state.status?.model?.id || '';
  return sortedModels(state.models?.models)
    .filter((m) => !fitInfo(m).blocked)
    .map((m) => {
      const mc = machineOf(m);
      return {
        key: `model:${m.id}`, label: `Use ${m.name || m.id}`, icon: 'cube', keywords: ['model', 'switch', String(m.quant || '')],
        meta: [mc ? mc.name : '', m.quant || ''].filter(Boolean).join(' · '),
        tag: m.id === current ? PALETTE_T.current : '',
        run: () => { if (m.id !== current) selectModel(m); },
      };
    });
}

function settingsItems() {
  const features = Array.isArray(state.status?.features) ? state.status.features : [];
  const remote = state.auth?.local === false;
  return TABS
    .filter((t) => !t.feature || features.includes(t.feature))
    .map((t) => {
      const label = remote && t.remoteLabel ? t.remoteLabel : t.label;
      return {
        key: `settings:${t.id}`, label: `Settings: ${label}`, icon: t.icon, keywords: ['settings', 'preferences', 'options', label],
        kbd: t.id === 'general' ? kbd('mod', ',') : '',
        run: () => navigate(`#/settings/${t.id}`),
      };
    });
}

function projectItems() {
  if (!projectsSupported()) return [];
  return (state.projects || []).map((p) => ({
    key: `project:${p.id}`, label: projectName(p), icon: 'folder', meta: timeAgo(p.updatedAt),
    run: () => navigate(`#/project/${p.id}`),
  }));
}

/** The sections for what was typed (q) and the PC's text search (found). */
export function buildSections(q, found, ctx) {
  const chats = plainChats(state.chats);
  const openId = state.route.name === 'chat' ? state.route.id : '';
  if (!q) {
    const recent = chats.filter((c) => c.id !== openId && inSidebar(c))
      .sort((a, b) => String(b.updatedAt || '').localeCompare(String(a.updatedAt || '')))
      .slice(0, LIMITS.recent).map((c) => chatItem(c));
    // Oracle 3.10: the replies being written and the ones that wait for an answer, wherever they are.
    const now = (state.chats || []).filter((c) => c.asking || c.generating).sort((a, b) => Number(!!b.asking) - Number(!!a.asking))
      .slice(0, LIMITS.chats).map((c) => ({ ...chatItem(c, c.asking ? PALETTE_T.asks : PALETTE_T.writing), key: `now:${c.id}`, icon: c.asking ? 'question' : 'chat' }));
    return [
      { label: PALETTE_T.now, items: now },
      { label: PALETTE_T.recent, items: recent.filter((it) => !now.some((x) => x.key === it.key.replace('chat:', 'now:'))) },
      { label: PALETTE_T.actions, items: actionItems(ctx).filter((a) => a.suggest) },
    ];
  }
  const named = rank(chats.map((c) => ({ ...chatItem(c), keywords: [] })), q, LIMITS.chats);
  const shown = new Set(named.map((it) => it.key));
  const inText = [];
  if (found && found.q === q && Array.isArray(found.hits)) {
    const byId = new Map(chats.map((c) => [c.id, c]));
    for (const hit of found.hits) {
      const c = byId.get(hit?.chatId);
      if (!c || shown.has(`chat:${c.id}`)) continue;
      shown.add(`chat:${c.id}`);
      inText.push(chatItem(c, String(hit.snippet || '').replace(/\s+/g, ' ').trim()));
      if (inText.length >= LIMITS.inText) break;
    }
  }
  return [
    { label: PALETTE_T.chats, items: named },
    { label: PALETTE_T.inText, items: inText },
    { label: PALETTE_T.projects, items: rank(projectItems(), q, LIMITS.projects) },
    { label: PALETTE_T.actions, items: rank(actionItems(ctx), q, LIMITS.actions) },
    { label: PALETTE_T.models, items: rank(modelItems(), q, LIMITS.models) },
    { label: PALETTE_T.settings, items: rank(settingsItems(), q, LIMITS.settings) },
  ];
}
