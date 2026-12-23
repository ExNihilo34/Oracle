// Oracle Java local settings.
import { api } from '../api.js';
import { h, icon, mark, iconButton, switchControl, segmented, radioKeys, progressBar, setProgress, keepFocus, fmtBytes, fmtGB, timeAgo, copyText, pct, isPhone, metaLine, fitInfo, storage, isMac, coarsePointer } from './dom.js';
import { state, set, on, navigate } from './store.js';
import { openModal, openMenu, confirmDialog, promptDialog, choiceDialog } from './overlay.js';
import { toast } from './toasts.js';
import { refreshModels, unloadModel, reloadModel, sortedModels, machineOf, shortName, modelsByMachine } from './modelpicker.js';
import { remindersSettings } from './reminders.js';
import { ownSupported } from './ownstate.js';
import { liveSettings } from './live.js';
import { onPC, canManageDevice, reachableFromOtherDevices, remoteConflictView, PC_ONLY_NOTE, PC_ONLY_SETTINGS } from './access.js';
import { openApiKeyDialog } from './apikey.js';
import { downloadSlot, downloadState } from './downloads.js';
import { openFolderPicker } from './folderpicker.js';
import { shareGroup } from './reach.js';
import { clusterGroup } from './cluster.js';
import { screenSettings } from './screenbar.js';
import { openMemory, loadMemory } from './memory.js';
import { T as MEMORY_T, memoryLine, recentOf } from './memorystate.js';
import { councilPage } from './councilsettings.js';
import { lessonsPage } from './lessons.js';
import { foldersPage } from './workfolders.js';
import { fmtMB } from './voicestate.js';
import { Speaker } from './speaker.js';
import { renderMarkdown } from '../markdown.js';
import { UPDATE_MODES, updateLine, updateKey } from './updates.js';
import { machineState, memoryText, osName, poolLine, poolSegments, countdown, codeDigits, formatCodeInput, PLACEMENTS, placementDetail, linkLine } from './machinestate.js';
import { appearance, setAppearance, THEMES, TEXT_SIZES, CHAT_WIDTHS, CODE_WRAPS } from './appearance.js';
import { clearDrafts } from './drafts.js';
import { serverProblem, MODELS_HIDDEN_TEXT } from './modelline.js';
import { openShortcuts } from './shortcuts.js';

/** Oracle runs on a Mac (status.app.os): the few words that differ from a Windows PC. */
const hostIsMac = () => state.status?.app?.os === 'darwin';
const hostWord = () => (hostIsMac() ? 'Mac' : 'PC');
const loginLabel = () => (hostIsMac() ? 'Open at login' : 'Start with Windows');

const REPO_URL = 'https://github.com/ExNihilo34/oracle';
const DOCS_URL = 'https://github.com/ExNihilo34/oracle/tree/main/docs';
const VC_REDIST_URL = 'https://aka.ms/vc14/vc_redist.x64.exe';

export const TABS = [
  { id: 'general', label: 'General', icon: 'sliders' },
  { id: 'appearance', label: 'Appearance', icon: 'appearance' },
  { id: 'personality', label: 'Personality', icon: 'chat' },
  { id: 'models', label: 'Models', icon: 'cube' },
  { id: 'tools', label: 'Tools', icon: 'globe', feature: 'tools' },
  { id: 'council', label: 'Council', icon: 'council', feature: 'council' },
  { id: 'folders', label: 'Folders', icon: 'folder', feature: 'folders' },
  { id: 'memory', label: 'Memory', icon: 'bookmark', feature: 'memory' },
  { id: 'learning', label: 'Learning', icon: 'lightbulb', feature: 'lessons' },
  { id: 'voice', label: 'Voice', icon: 'mic', feature: 'voice' },
  { id: 'reminders', label: 'Reminders', icon: 'clock' },
  { id: 'engine', label: 'llama.cpp', icon: 'chip' },
  { id: 'logs', label: 'Logs', icon: 'terminal' },
  { id: 'about', label: 'About', icon: 'info' },
];

const BACKEND_LABELS = { auto: 'Recommended', cuda: 'CUDA (NVIDIA)', vulkan: 'Vulkan', cpu: 'Processor only', hip: 'ROCm (AMD)', sycl: 'SYCL (Intel)', custom: 'My own build' };
const REMOTE_STATES = {
  off: ['Off', ''],
  'needs-install': ['Tailscale isn’t installed', 'warn'],
  'needs-login': ['Sign in to Tailscale', 'warn'],
  'needs-https': ['Turn on HTTPS in Tailscale', 'warn'],
  starting: ['Starting…', 'warn pulse'],
  on: ['On', 'ok'],
  error: ['Something needs attention', 'err'],
};

let dlg = null;

/** True when this browser is another device (an iPhone, a laptop) rather than the PC itself. */
const isRemoteClient = () => !onPC(state.auth);
const tabLabel = (t) => (isRemoteClient() && t.remoteLabel ? t.remoteLabel : t.label);

export function settingsOpen() {
  return !!dlg;
}

export function closeSettings() {
  dlg?.modal.close();
}

/** Resolves true when Settings may be left now (asks first when a page has unsaved changes). */
export async function settingsMayClose() {
  return !dlg || dlg.mayLeave();
}

/**
 * The page ({tab, sub}) that wants to be asked before it is left (a model's settings), or null.
 * Its own ways out ask by themselves; the app asks for the ones it can't see coming (the
 * browser's Back).
 */
export function settingsGuardedPage() {
  return dlg && dlg.guard ? { tab: dlg.tab || '', sub: dlg.sub || '' } : null;
}

// ---------------------------------------------------------------------------------------------
// Building blocks
// ---------------------------------------------------------------------------------------------

function row({ label, desc, control, onClick, cls = '', mono = false, id }) {
  const text = h('div', { class: 'row-text' },
    typeof label === 'string' ? h('div', { class: `row-label${mono ? ' mono' : ''}`, id }, label) : label,
    desc ? (typeof desc === 'string' ? h('div', { class: 'row-desc' }, desc) : desc) : null);
  const r = h('div', { class: `row ${cls}`.trim() }, text, control ? h('div', { class: 'row-control' }, control) : null);
  if (onClick) {
    r.classList.add('is-clickable');
    r.tabIndex = 0;
    r.setAttribute('role', 'button');
    r.addEventListener('click', onClick);
    r.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onClick(); } });
  }
  return r;
}

function group(label, rows, { note, action } = {}) {
  return h('section', { class: 'group' },
    label || action ? h('div', { class: 'group-label' }, h('span', {}, label || ''), action || null) : null,
    h('div', { class: 'group-body' }, rows.filter(Boolean)),
    note ? (note instanceof Element && note.classList.contains('group-note') ? note : h('p', { class: 'group-note' }, note)) : null);
}

/** The muted line shown instead of a control only the PC may use. */
function pcOnlyNote(text = PC_ONLY_NOTE) {
  return h('p', { class: 'group-note pc-only-note' }, text);
}

/** A section whose controls are all PC-only: its label and one muted line, no empty box. */
function pcOnlySection(label, text = PC_ONLY_NOTE, { action } = {}) {
  return h('section', { class: 'group' }, h('div', { class: 'group-label' }, h('span', {}, label), action || null), pcOnlyNote(text));
}

/** The page title row. The dialog adds its close button to it (see showPage). */
function pageHead(title, { back = null, titleAttr } = {}) {
  return h('div', { class: 'page-head' }, back, h('h1', { title: titleAttr }, title));
}

function loadingPage(title) {
  return h('div', {}, pageHead(title), h('div', { class: 'page-loading' },
    h('div', { class: 'skeleton-block', style: { height: '56px' } }), h('div', { class: 'skeleton-block', style: { height: '56px' } }), h('div', { class: 'skeleton-block', style: { height: '112px' } })));
}

function errorBox(message, retry) {
  const btn = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, 'Try again');
  btn.addEventListener('click', retry);
  return h('div', { class: 'page-error', role: 'alert' }, icon('alert', 18), h('span', {}, message), btn);
}

/** A select that looks like the rest of the app (menu of options with a check). */
function selectControl(options, value, onChange, label) {
  const text = h('span', {});
  const btn = h('button', { type: 'button', class: 'select-btn', 'aria-haspopup': 'menu', 'aria-label': label }, text, icon('chevronDown', 16));
  let current = value;
  const show = () => { text.textContent = (options.find((o) => String(o.value) === String(current)) || options[0]).label; };
  btn.addEventListener('click', () => {
    openMenu(btn, options.map((o) => ({
      label: o.label, checked: String(o.value) === String(current),
      onSelect: () => { current = o.value; show(); onChange(o.value); },
    })), { placement: 'bottom-end', title: label });
  });
  show();
  btn.setValue = (v) => { current = v; show(); };
  return btn;
}

function externalButton(label, href, cls = 'btn btn-secondary btn-sm') {
  return h('a', { class: cls, href, target: '_blank', rel: 'noopener noreferrer' }, label, icon('external', 14));
}

function copyButton(getText, label = 'Copy') {
  const btn = iconButton('copy', label, { size: 16, cls: 'sm' });
  btn.addEventListener('click', async () => {
    if (await copyText(getText())) {
      btn.replaceChildren(icon('check', 16));
      setTimeout(() => btn.replaceChildren(icon('copy', 16)), 1500);
    } else {
      toast("Couldn't copy. Select the text and copy it instead.", { kind: 'error' });
    }
  });
  return btn;
}

/** Load the settings from the PC again (after a reconnect: Oracle may have restarted meanwhile). */
export async function loadSettings() {
  const settings = await api.get('/api/settings');
  // Nothing new: leave the pages that show the settings (and what is being typed in them) alone.
  if (settings && typeof settings === 'object' && JSON.stringify(settings) !== JSON.stringify(state.settings)) set({ settings });
  return settings;
}

/** Save some settings (the PC applies only what changed; a stale page loads them again once). */
export async function saveSettings(patch) {
  let prev = state.settings || {};
  set({ settings: { ...prev, ...patch } });
  try {
    let saved;
    try {
      saved = await api.put('/api/settings', { ...prev, ...patch });
    } catch (err) {
      if (err.status !== 409) throw err;
      // The PC no longer knows the settings this page loaded (Oracle restarted or was updated, or
      // they were changed a lot somewhere else): load them again and make just this change to them.
      prev = await api.get('/api/settings');
      saved = await api.put('/api/settings', { ...prev, ...patch });
    }
    if (saved && typeof saved === 'object') set({ settings: saved });
  } catch (err) {
    set({ settings: prev });
    toast(err.message, { kind: 'error' });
    throw err;
  }
}

/**
 * Add a folder to the model folders (PC only) and have Oracle read it: the one way a folder gets
 * there, from Settings and from first-run setup alike. A failure is shown as a toast and thrown.
 */
export async function addModelFolder(path) {
  if (!Array.isArray(state.settings?.modelFolders)) await loadSettings();
  const folders = Array.isArray(state.settings?.modelFolders) ? state.settings.modelFolders : [];
  if (!folders.includes(path)) await saveSettings({ modelFolders: [...folders, path] });
  api.post('/api/models/rescan', {}).catch(() => {});
}

/** Does the PC have this part of Oracle (Status.features)? */
const hasFeature = (name) => Array.isArray(state.status?.features) && state.status.features.includes(name);

function settingSwitch(key, label) {
  if (PC_ONLY_SETTINGS.includes(key) && isRemoteClient()) return null; // the PC would refuse it (403)
  return switchControl(state.settings?.[key] !== false && !!state.settings?.[key], (v, el) => {
    saveSettings({ [key]: v }).catch(() => el.setAttribute('aria-checked', String(!v)));
  }, label);
}

// ---------------------------------------------------------------------------------------------
// Pages
// ---------------------------------------------------------------------------------------------

function generalPage() {
  const s = state.settings || {};
  const nameInput = h('input', { class: 'input', type: 'text', value: s.userName || '', placeholder: 'Your first name', maxlength: '40', 'aria-labelledby': 'set-name', autocomplete: 'given-name' });
  let t = null;
  const saveName = () => {
    clearTimeout(t);
    const v = nameInput.value.trim();
    if (v !== (state.settings?.userName || '')) saveSettings({ userName: v }).catch(() => {});
  };
  nameInput.addEventListener('input', () => { clearTimeout(t); t = setTimeout(saveName, 700); });
  nameInput.addEventListener('blur', saveName);
  nameInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); saveName(); nameInput.blur(); } });

  const el = h('div', {}, pageHead('General'),
    group('Profile', [row({ label: 'Your name', id: 'set-name', desc: 'Used in the greeting on a new chat.', control: nameInput, cls: 'wrap-control' })]),
    group(`On your ${hostWord()}`, [
      row({ label: 'Open chat in browser mode', desc: 'Open your browser automatically when using the --browser option. The desktop launcher always opens the Java app.', control: settingSwitch('openChatOnStartup', 'Open chat at startup') }),
    ], { note: isRemoteClient() ? pcOnlyNote(`You can change “${loginLabel()}” on the ${hostWord()} running Oracle.`) : undefined }),
    group('Chat', [
      coarsePointer() ? null : row({ label: 'Keyboard shortcuts', desc: `Press ${shortcutWords('/')} any time to see them, or ${shortcutWords('K')} to jump anywhere.`, control: shortcutsButton() }),
      row({ label: 'Enter to send', desc: s.sendWithEnter === false ? 'Press Ctrl+Enter to send. Enter adds a new line.' : 'Shift+Enter adds a new line.', control: switchControl(s.sendWithEnter !== false, (v, sw) => {
        saveSettings({ sendWithEnter: v }).then(() => { sw.closest('.row').querySelector('.row-desc').textContent = v ? 'Shift+Enter adds a new line.' : 'Press Ctrl+Enter to send. Enter adds a new line.'; }).catch(() => sw.setAttribute('aria-checked', String(!v)));
      }, 'Enter to send') }),
    ]));

  if (isRemoteClient()) {
    const out = h('button', { type: 'button', class: 'btn btn-danger btn-sm' }, icon('logout', 14), 'Sign out');
    out.addEventListener('click', async () => {
      const ok = await confirmDialog({ title: 'Sign out of this device?', message: 'You’ll need a new pairing code from your PC to use Oracle here again.', confirm: 'Sign out', danger: true });
      if (!ok) return;
      try { await api.post('/api/logout', {}); } catch { /* signed out anyway */ }
      clearDrafts(); // (words typed on this device and not sent go with it)
      location.hash = '';
      location.reload();
    });
    el.appendChild(group('This device', [row({ label: state.auth.device?.name || 'This device', desc: 'Connected to your PC with a pairing code.', control: out })]));
  }
  return el;
}

/** A shortcut with the modifier key, as written in a sentence: "Ctrl+K", or "⌘K" on a Mac. */
const shortcutWords = (key) => (isMac ? `⌘${key}` : `Ctrl+${key}`);

function shortcutsButton() {
  const btn = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, icon('keyboard', 14), 'Show');
  btn.addEventListener('click', () => openShortcuts());
  return btn;
}

// ---- Appearance (Oracle 3.0) -------------------------------------------------------------------
// Text size, chat width and long code lines are this device's own (ui/appearance.js, localStorage):
// a phone and a big monitor want different things. The background animation is a setting of the
// PC, as before (and the page keeps a copy in localStorage for the sign-in screen).

function appearancePage() {
  const a = appearance();
  const preview = h('div', { class: 'appearance-preview', 'aria-hidden': 'true' },
    h('div', { class: 'appearance-preview-user' }, h('span', { class: 'bubble' }, 'What should I cook tonight?')),
    h('div', { class: 'md' }, h('p', {}, 'Something quick: a ', h('strong', {}, 'lemon and garlic pasta'), ' takes about 15 minutes and needs only what most kitchens have.')),
    h('pre', { class: 'appearance-preview-code' }, h('code', {}, 'boil(water); add(pasta); zest(lemon); fry(garlic, olive_oil); toss(everything, parmesan, black_pepper);')));
  const choice = (name, options, label) => segmented(options, a[name], (v) => {
    const applied = setAppearance(name, v);
    if (name === 'theme') set({ readingTheme: applied.theme });
  }, { label });

  const rainNow = () => (state.settings?.digitalRain === false ? 'off' : state.settings?.rainStrength === 'full' ? 'full' : 'quiet');
  const rain = segmented([{ value: 'off', label: 'Off' }, { value: 'quiet', label: 'Quiet' }, { value: 'full', label: 'Full' }], rainNow(),
    (v) => saveSettings(v === 'off' ? { digitalRain: false } : { digitalRain: true, rainStrength: v })
      .then(() => { storage('digitalRain', v === 'off' ? '0' : '1'); if (v !== 'off') storage('rainStrength', v); })
      .catch(() => rain.setValue(rainNow())), { label: 'Background animation' });

  return h('div', {}, pageHead('Appearance'),
    preview,
    group('On this device', [
      row({ label: 'Theme', desc: 'Matrix uses green on black.', control: choice('theme', THEMES, 'Theme'), cls: 'wrap-control theme-choice' }),
      row({ label: 'Text size', desc: 'The size of the messages in a chat.', control: choice('textSize', TEXT_SIZES, 'Text size'), cls: 'wrap-control' }),
      row({ label: 'Chat width', desc: 'Wide gives replies more room on a big screen.', control: choice('chatWidth', CHAT_WIDTHS, 'Chat width'), cls: 'wrap-control' }),
      row({ label: 'Long code lines', desc: 'Wrap shows each line in full instead of scrolling sideways.', control: choice('codeWrap', CODE_WRAPS, 'Long code lines'), cls: 'wrap-control' }),
    ], { note: 'These are kept on this device only, so your phone and your computer can differ.' }),
    group(`On every device connected to ${isRemoteClient() ? 'your' : 'this'} ${hostWord()}`, [
      row({ label: 'Background animation', desc: 'Digital rain in Matrix and Blue. Reduced motion turns it off.', control: rain, cls: 'wrap-control' }),
    ]));
}

// ---- Personality (Oracle 2.8) ------------------------------------------------------------------
// The words every model reads first, in every chat, project chat and thread (oracle/persona.py).
// The setting "personality" is "" while it is Oracle's default (sent as personalityDefault).

function personalityPage(ctx) {
  const s = state.settings || {};
  const def = typeof s.personalityDefault === 'string' ? s.personalityDefault : '';
  const saved = () => (state.settings?.personality || '').trim() || def;
  const text = h('textarea', { class: 'textarea persona-text', rows: '14', spellcheck: 'true', maxlength: '12000', 'aria-label': 'Oracle’s personality' });
  text.value = saved();
  const save = h('button', { type: 'button', class: 'btn btn-primary btn-sm', disabled: true }, 'Save');
  const cancel = h('button', { type: 'button', class: 'btn btn-ghost btn-sm', disabled: true }, 'Undo changes');
  const reset = h('button', { type: 'button', class: 'link-btn' }, 'Reset to default');
  const status = h('span', { class: 'foot-note', 'aria-live': 'polite' });
  const norm = (v) => v.replace(/\r\n?/g, '\n').trim();
  const dirty = () => norm(text.value) !== norm(saved());
  const paint = () => {
    const changed = dirty();
    save.disabled = !changed;
    cancel.disabled = !changed;
    const isDefault = norm(text.value) === norm(def);
    reset.hidden = isDefault;
    status.textContent = changed ? 'Not saved yet.' : isDefault ? 'Oracle’s default personality.' : 'Your own personality.';
  };
  text.addEventListener('input', paint);

  async function saveNow(value = text.value) {
    const v = norm(value);
    save.disabled = true;
    try {
      // The default is stored as "" so that a better default in a later Oracle reaches you too.
      await saveSettings({ personality: v === norm(def) ? '' : v });
      text.value = saved();
      toast('Saved. The next reply uses it.', { kind: 'success' });
      paint();
      return true;
    } catch {
      paint();
      return false;
    }
  }
  save.addEventListener('click', () => saveNow());
  cancel.addEventListener('click', () => { text.value = saved(); paint(); });
  reset.addEventListener('click', async () => {
    const ok = await confirmDialog({ title: 'Reset to the default personality?', message: 'Your own text is replaced by Oracle’s default.', confirm: 'Reset' });
    if (!ok) return;
    text.value = def;
    await saveNow(def);
  });
  // Done, the X, Esc and Back would otherwise drop the changes without a word.
  ctx.guard(async () => {
    if (!dirty()) return true;
    const choice = await choiceDialog({
      title: 'Save your changes?',
      message: 'You changed Oracle’s personality, but it isn’t saved yet.',
      buttons: [{ label: 'Cancel', value: 'stay', cls: 'btn-ghost' }, { label: 'Discard', value: 'discard' }, { label: 'Save', value: 'save', cls: 'btn-primary' }],
    });
    if (choice === 'save') return saveNow();
    return choice === 'discard';
  });
  ctx.watch('settings', () => { if (!dirty()) { text.value = saved(); paint(); } });
  paint();

  return h('div', {}, pageHead('Personality'),
    h('p', { class: 'page-intro' }, 'Choose how Oracle answers. These instructions apply to every chat, including chats in projects.'),
    group('Personality', [
      row({ label: 'Use this personality', desc: 'Off: models get only each chat’s own system prompt and Oracle’s tool instructions.', control: settingSwitch('personalityOn', 'Use this personality') }),
      h('div', { class: 'row stack' },
        h('div', { class: 'row-text' }, h('div', { class: 'row-label' }, 'Instructions'),
          h('div', { class: 'row-desc' }, '{name} becomes your name from General. Short, clear lines work best with small models. A model’s own system prompt (Models) is added after this and wins where they differ.')),
        text),
    ], { action: reset }),
    h('div', { class: 'settings-foot' }, status, h('div', { class: 'grow' }), cancel, save));
}

// ---- Models ---------------------------------------------------------------------------------

function modelMeta(m, cls = 'model-meta') {
  return metaLine(m, { cls, params: true });
}

/** {cls, text} of the state badge for a model row, or null when it has none. */
function badgeSpec(m, cur) {
  const isCur = m.id === cur.id;
  const st = isCur ? cur.state : m.state;
  if (st === 'loaded') return { cls: 'badge accent', text: 'Loaded' };
  if (st === 'loading') return { cls: 'badge warning tnum', text: `Loading ${pct(isCur ? cur.progress : m.progress)}` };
  if (st === 'failed') return { cls: 'badge danger', text: 'Failed' };
  if (st === 'sleeping') return { cls: 'badge', text: 'Sleeping' };
  return null;
}

/**
 * The Installed view. Each part redraws only itself: the model list when the list changes, the
 * state badges when a model loads (in place), the folder rows when a folder is added or removed.
 * The page is never rebuilt as a whole, so the folder field keeps what is typed in it and keyboard
 * focus stays where it is while a model loads.
 */
function modelsInstalled(ctx) {
  const pc = !isRemoteClient();

  // ---- llama.cpp stopped: the models it lists (downloads, other machines') are missing for that
  // reason, not because they are gone (a PC with all its models in llama.cpp's download folder
  // showed "No models yet" while llama.cpp couldn't start, 2026-12-20).
  const serverNote = h('div', {});
  let serverKey = null;
  function renderServerNote() {
    const problem = serverProblem(state.status);
    if (problem === serverKey) return;
    serverKey = problem;
    if (!problem) { serverNote.replaceChildren(); return; }
    const why = h('button', { type: 'button', class: 'link-btn' }, 'See why');
    why.addEventListener('click', () => ctx.show('engine'));
    serverNote.replaceChildren(h('div', { class: 'warn-card', role: 'status' }, icon('warning', 16), h('div', {}, MODELS_HIDDEN_TEXT, ' ', why)));
  }
  renderServerNote();
  ctx.watch('status', renderServerNote);

  // ---- models on this PC
  const listBox = h('div', {});
  let names = new Map(); // model id -> {model, nameEl, badge}
  function renderBadges() {
    const cur = state.status?.model || {};
    for (const entry of names.values()) {
      const spec = badgeSpec(entry.model, cur);
      if (!spec) {
        entry.badge?.remove();
        entry.badge = null;
        continue;
      }
      if (!entry.badge) {
        entry.badge = h('span', {});
        entry.nameEl.appendChild(entry.badge);
      }
      if (entry.badge.className !== spec.cls) entry.badge.className = spec.cls;
      if (entry.badge.textContent !== spec.text) entry.badge.textContent = spec.text;
    }
  }
  function renderList() {
    const models = state.models?.models;
    if (!models) {
      listBox.replaceChildren(h('div', { class: 'page-loading', style: { marginBottom: '24px' } },
        h('div', { class: 'skeleton-block', style: { height: '64px' } }), h('div', { class: 'skeleton-block', style: { height: '64px' } })));
      return;
    }
    const focused = listBox.contains(document.activeElement) ? document.activeElement.closest('[data-model]')?.dataset.model : null;
    names = new Map();
    const modelRow = (m) => {
      const nameEl = h('div', { class: 'model-row-name' }, h('span', {}, machineOf(m) ? shortName(m) : m.name));
      names.set(m.id, { model: m, nameEl, badge: null });
      const r = row({
        label: nameEl,
        desc: h('div', {}, modelMeta(m), m.usable === false && m.problem ? h('div', { class: 'model-problem' }, m.problem) : null),
        control: icon('chevronRight', 16, 'chev'),
        cls: m.usable === false || m.fit === 'too-big' ? 'is-muted' : '',
        onClick: () => ctx.show('models', `model:${m.id}`),
      });
      r.dataset.model = m.id;
      return r;
    };
    // This machine's models, then each other machine's (Settings → Machines) in a group of its own.
    const [own, ...others] = modelsByMachine(models);
    const rows = own.models.map(modelRow);
    listBox.replaceChildren(
      group(`On this ${hostWord()}`, rows.length ? rows : [row({ label: 'No models yet', desc: 'Add a folder containing GGUF files below.' })]),
      ...others.map((g) => group(`On ${g.machine.name}`, g.models.map(modelRow), { note: `These run on ${g.machine.name}, so your ${hostWord()}'s memory stays free. Download or delete them there.` })));
    renderBadges();
    if (focused) listBox.querySelector(`[data-model="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
  }
  renderList();
  ctx.watch('models', renderList);
  ctx.watch('status', renderBadges);

  // ---- folders
  const currentFolders = () => (Array.isArray(state.settings?.modelFolders) ? state.settings.modelFolders : []);
  const addInput = h('input', { class: 'input mono', type: 'text', placeholder: 'Add a folder, e.g. D:\\AI\\Models', 'aria-label': 'Folder path', spellcheck: 'false' });
  const addBtn = h('button', { type: 'submit', class: 'btn btn-secondary' }, 'Add');
  // "Browse…" opens the folder dialog; the folder chosen there is added like a typed one.
  const browseBtn = h('button', { type: 'button', class: 'btn btn-secondary' }, icon('folder', 16), 'Browse…');
  browseBtn.addEventListener('click', async () => {
    const picked = await openFolderPicker();
    if (!picked) return;
    addInput.value = picked.path;
    addForm.requestSubmit();
  });
  const addForm = h('form', { class: 'add-row folder-add' }, addInput, browseBtn, addBtn);
  const addRow = h('div', { class: 'row' }, addForm);
  const rescan = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, icon('refresh', 14), 'Rescan');
  rescan.addEventListener('click', async () => {
    try {
      await api.post('/api/models/rescan', {});
      toast('Looking for new models…', { kind: 'info' });
      setTimeout(refreshModels, 1200);
    } catch (err) { toast(err.message, { kind: 'error' }); }
  });
  // Adding a folder is PC-only (a folder is something the PC opens); removing one works anywhere.
  const folderNote = 'Oracle also checks the Hugging Face, LM Studio and llama.cpp caches and E:\\Local AI. Add other folders here.';
  const folderBox = h('div', {});
  let folderKey = null;
  function folderRow(f) {
    const r = row({
      label: h('div', { class: 'folder-path', title: f }, f),
      control: iconButton('x', `Remove ${f}`, { size: 16, cls: 'sm', tip: 'Remove folder', onClick: async () => {
        const all = [...folderBox.querySelectorAll('.folder-row .icon-btn')];
        const at = all.findIndex((b) => r.contains(b));
        try { await saveSettings({ modelFolders: currentFolders().filter((x) => x !== f) }); } catch { return; /* toast shown */ }
        renderFolders();
        // Keep the keyboard's place: the next folder's button, else the last one, else the field.
        const left = [...folderBox.querySelectorAll('.folder-row .icon-btn')];
        (left[Math.min(at, left.length - 1)] || (pc ? addInput : rescan)).focus({ preventScroll: true });
      } }),
      cls: 'folder-row',
    });
    return r;
  }
  function renderFolders() {
    const folders = currentFolders();
    const key = JSON.stringify(folders);
    if (key === folderKey) return;
    const rows = folders.map(folderRow);
    if (pc && folderKey !== null) {
      // The row with the field stays where it is (it may have focus and half a path in it).
      for (const old of folderBox.querySelectorAll('.folder-row')) old.remove();
      addRow.before(...rows);
    } else if (pc) {
      folderBox.replaceChildren(group('Model folders', [...rows, addRow], { action: rescan, note: folderNote }));
    } else if (rows.length) {
      folderBox.replaceChildren(group('Model folders', rows, { action: rescan, note: pcOnlyNote(`${folderNote} You can add folders on the PC running Oracle.`) }));
    } else {
      folderBox.replaceChildren(pcOnlySection('Model folders', 'You can add folders on the PC running Oracle.', { action: rescan }));
    }
    folderKey = key;
  }
  addForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const v = addInput.value.trim();
    if (!v) return;
    if (currentFolders().includes(v)) { toast('That folder is already in the list.', { kind: 'info' }); return; }
    addBtn.disabled = true;
    try {
      await addModelFolder(v);
      if (addInput.value.trim() === v) addInput.value = '';
      toast('Folder added. Looking for models…', { kind: 'success' });
      renderFolders();
      // Oracle reads the folder in the background: show what it found (a big folder takes longer).
      setTimeout(refreshModels, 1200);
      setTimeout(refreshModels, 5000);
    } catch { /* toast shown */ }
    addBtn.disabled = false;
  });
  renderFolders();
  ctx.watch('settings', renderFolders);

  // ---- memory
  const s = state.settings || {};
  const idle = selectControl([
    { value: 0, label: 'Never' }, { value: 10, label: 'After 10 minutes' }, { value: 30, label: 'After 30 minutes' }, { value: 60, label: 'After 1 hour' },
  ], s.idleUnloadMinutes || 0, (v) => saveSettings({ idleUnloadMinutes: Number(v) }).catch(() => {}), 'Free GPU memory when idle');
  return h('div', {},
    serverNote,
    listBox,
    folderBox,
    group('Memory', [
      row({ label: 'Load the last model at startup', desc: 'So you can chat right after turning on your PC.', control: settingSwitch('autoLoadLastModel', 'Load the last model at startup') }),
      row({ label: 'Free GPU memory when idle', desc: 'Unload the model when Oracle hasn’t been used for a while.', control: idle }),
      row({ label: 'Reload model now', desc: 'Restart the selected local model.', control: (() => { const b = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, icon('refresh', 14), 'Reload'); b.addEventListener('click', reloadModel); return b; })() }),
      row({ label: 'Unload model now', desc: 'Frees GPU memory, for example before gaming.', control: (() => { const b = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, icon('eject', 14), 'Unload'); b.addEventListener('click', unloadModel); return b; })() }),
    ]));
}

const CONTEXT_OPTIONS = [
  { value: 0, label: 'Auto' }, { value: 4096, label: '4K' }, { value: 8192, label: '8K' }, { value: 16384, label: '16K' },
  { value: 32768, label: '32K' }, { value: 65536, label: '64K' }, { value: 131072, label: '128K' }, { value: -1, label: 'Max' },
];
const SAMPLING = [
  { key: 'temperature', label: 'Temperature', desc: 'Higher is more creative, lower is more focused.', min: 0, max: 2, step: 0.05, def: 0.8 },
  { key: 'topP', label: 'Top-p', desc: 'Only consider the most likely words that add up to this share.', min: 0, max: 1, step: 0.01, def: 0.95 },
  { key: 'topK', label: 'Top-k', desc: 'Only consider this many of the most likely words.', min: 0, max: 200, step: 1, def: 40 },
  { key: 'minP', label: 'Min-p', desc: 'Ignore words much less likely than the best one.', min: 0, max: 1, step: 0.01, def: 0.05 },
];

function slider(spec, value, onInput) {
  const input = h('input', { type: 'range', class: 'slider', min: String(spec.min), max: String(spec.max), step: String(spec.step), value: String(value), 'aria-label': spec.label });
  const out = h('span', { class: 'slider-value' });
  const update = () => {
    const v = Number(input.value);
    out.textContent = spec.step >= 1 ? String(v) : v.toFixed(2);
    input.style.setProperty('--fill', `${((v - spec.min) / (spec.max - spec.min)) * 100}%`);
  };
  input.addEventListener('input', () => { update(); onInput(Number(input.value)); });
  update();
  const wrap = h('div', { class: 'slider-wrap' }, input, out);
  wrap.setValue = (v) => { input.value = String(v); update(); };
  return wrap;
}

function modelSettingsView(ctx, modelId) {
  const m = (state.models?.models || []).find((x) => x.id === modelId);
  const backBtn = h('button', { type: 'button', class: 'icon-btn back-btn', 'aria-label': 'Back to models', 'data-tip': 'Back' }, icon('chevronLeft', 18));
  backBtn.addEventListener('click', () => ctx.show('models'));
  if (!m) return h('div', {}, pageHead('Model', { back: backBtn }), errorBox(String(modelId).includes('@') ? 'The machine this model is on can’t be reached right now.' : `This model is no longer on your ${hostWord()}.`, () => ctx.show('models')));
  const s = { ...(m.settings || {}) };
  const ctxOptions = CONTEXT_OPTIONS.map((o) => (o.value === -1 && m.contextMax ? { ...o, label: `Max (${Math.round(m.contextMax / 1024)}K)` } : o));
  const gpuMode = !s.gpuLayers || s.gpuLayers === 'auto' ? '' : s.gpuLayers === 'all' ? 'all' : 'custom';

  // Changes are collected here and saved together: saving reloads the model if it is loaded, so
  // saving on every slider move would reload it again and again.
  const cleaned = () => Object.fromEntries(Object.entries(s).filter(([, v]) => v !== '' && v !== undefined && v !== null));
  const sig = (o) => JSON.stringify(Object.keys(o).sort().map((k) => [k, o[k]]));
  const original = sig(Object.fromEntries(Object.entries(m.settings || {}).filter(([, v]) => v !== '' && v !== undefined && v !== null)));
  const save = h('button', { type: 'button', class: 'btn btn-primary btn-sm', disabled: true }, 'Save');
  const cancel = h('button', { type: 'button', class: 'btn btn-ghost btn-sm' }, 'Cancel');
  // A model on another machine (Settings → Machines): how it loads is set over there, so this page
  // keeps only what goes with each request from here (the sampling settings and the system prompt).
  // (`source` too: a model of this machine in the list of the machine whose chats it shows is
  // another machine's over there, where its settings are saved.)
  const away = machineOf(m) || (m.source === 'machine' ? m.machine : null);
  const reloads = m.state === 'loaded' && !away;
  const note = h('span', { class: 'foot-note' }, away ? 'Changes apply to the next reply.' : reloads ? 'Saving reloads the model.' : 'Changes apply the next time the model loads.');
  const changed = () => { save.disabled = sig(cleaned()) === original; };

  const layersInput = h('input', { class: 'input', type: 'number', min: '0', max: '999', value: gpuMode === 'custom' ? s.gpuLayers : '', placeholder: 'Layers', 'aria-label': 'Number of GPU layers', style: { width: '96px' }, hidden: gpuMode !== 'custom' });
  const gpuSelect = selectControl([{ value: '', label: 'Auto' }, { value: 'all', label: 'All' }, { value: 'custom', label: 'Custom number' }], gpuMode, (v) => {
    layersInput.hidden = v !== 'custom';
    s.gpuLayers = v === 'custom' ? (layersInput.value || '32') : v;
    if (v === 'custom') { layersInput.value = s.gpuLayers; layersInput.focus(); }
    changed();
  }, 'GPU layers');
  layersInput.addEventListener('input', () => { s.gpuLayers = String(Math.max(0, parseInt(layersInput.value || '0', 10))); changed(); });
  const sliders = SAMPLING.map((spec) => {
    const sl = slider(spec, s[spec.key] ?? spec.def, (v) => { s[spec.key] = v; changed(); });
    return { spec, sl };
  });
  const reset = h('button', { type: 'button', class: 'link-btn' }, 'Reset');
  reset.addEventListener('click', () => {
    for (const { spec, sl } of sliders) { delete s[spec.key]; sl.setValue(spec.def); }
    changed();
  });
  const prompt = h('textarea', { class: 'textarea', rows: '4', placeholder: 'For example: You are a friendly assistant. Answer briefly.', 'aria-label': 'System prompt' });
  prompt.value = s.systemPrompt || '';
  prompt.addEventListener('input', () => { s.systemPrompt = prompt.value; changed(); });

  /** Save the changes. Resolves true when the PC has them. */
  async function saveNow() {
    save.disabled = true;
    try {
      await api.post('/api/models/settings', { id: m.id, settings: cleaned() });
      toast(reloads ? `Saved. Reloading ${m.name}…` : 'Saved', { kind: 'success' });
      await refreshModels();
      return true;
    } catch (err) {
      toast(err.message, { kind: 'error' });
      changed();
      return false;
    }
  }
  cancel.addEventListener('click', () => ctx.leave('models'));
  save.addEventListener('click', async () => { if (await saveNow()) ctx.leave('models'); });
  // Done, the X, Esc and Back would otherwise drop the changes without a word.
  ctx.guard(async () => {
    if (sig(cleaned()) === original) return true;
    const choice = await choiceDialog({
      title: 'Save your changes?',
      message: `You changed the settings for ${m.name}, but they aren’t saved yet.`,
      buttons: [{ label: 'Cancel', value: 'stay', cls: 'btn-ghost' }, { label: 'Discard', value: 'discard' }, { label: 'Save', value: 'save', cls: 'btn-primary' }],
    });
    if (choice === 'save') return saveNow();
    return choice === 'discard';
  });
  // Where it runs (ModelSettings.placement): shown once there are other machines (Settings →
  // Machines), or when it was set before.
  function placementRow() {
    if (away || (!(state.status?.machines?.paired > 0) && !s.placement)) return null;
    // (Oracle 3.1: with the saved choice shown, also which machines it uses now, and a warning
    // when one of them is on a slow connection.)
    const line = h('div', {});
    const warn = h('div', { class: 'row-desc placement-warning', role: 'note' });
    const show = (v) => {
      const d = placementDetail(m, v);
      line.textContent = d.text;
      warn.replaceChildren(...(d.warning ? [icon('warning', 14), h('span', {}, d.warning)] : []));
      warn.hidden = !d.warning;
    };
    show(s.placement || '');
    const desc = h('div', { class: 'row-desc' }, line, warn);
    const seg = segmented(PLACEMENTS, s.placement || '', (v) => {
      s.placement = v;
      show(v);
      changed();
    }, { label: 'Where it runs' });
    return row({ label: 'Where it runs', desc, control: seg, cls: 'wrap-control' });
  }
  let removeGroup = null;
  if (m.source === 'cache') {
    const del = h('button', { type: 'button', class: 'btn btn-danger btn-sm' }, icon('trash', 14), 'Delete');
    del.addEventListener('click', async () => {
      const ok = await confirmDialog({ title: `Delete ${m.name}?`, message: `This frees ${fmtBytes(m.sizeBytes)} on your PC. You can download it again later.`, confirm: 'Delete', danger: true });
      if (!ok) return;
      try {
        await api.del(`/api/models?id=${encodeURIComponent(m.id)}`);
        toast(`${m.name} deleted`, { kind: 'success' });
        await refreshModels();
        ctx.leave('models');
      } catch (err) { toast(err.message, { kind: 'error' }); }
    });
    removeGroup = group('', [row({ label: 'Delete this model', desc: `Frees ${fmtBytes(m.sizeBytes)}. You can download it again later.`, control: del })]);
  }

  return h('div', {},
    pageHead(m.name, { back: backBtn, titleAttr: m.name }),
    modelMeta(m, 'page-intro meta-line'),
    m.usable === false && m.problem ? h('div', { class: 'warn-card', role: 'note' }, icon('warning', 16), h('div', {}, m.problem)) : null,
    away ? group('Where it runs', [row({
      label: `On ${away.name}`,
      desc: `${away.name} does the work and your chats stay here. Its context size, GPU layers and thinking are set in Oracle on ${away.name} (Settings → Models).`,
      control: h('span', { class: 'badge' }, 'Other machine'),
    })]) : null,
    away ? null : group('Performance', [
      row({ label: 'Context size', desc: 'How much of the conversation the model can see at once. Bigger uses more memory.', control: selectControl(ctxOptions, s.contextSize ?? 0, (v) => { s.contextSize = Number(v); changed(); }, 'Context size') }),
      row({ label: 'GPU layers', desc: 'How much of the model runs on the graphics card. Auto fits it for you.', control: h('div', { style: { display: 'flex', gap: '8px' } }, layersInput, gpuSelect) }),
      placementRow(),
    ]),
    group('Behavior', [
      away ? null : row({ label: 'Thinking', desc: 'Let models that support it think before answering.', control: segmented([{ value: '', label: 'Auto' }, { value: 'on', label: 'On' }, { value: 'off', label: 'Off' }], s.thinking === 'auto' ? '' : (s.thinking || ''), (v) => { s.thinking = v; changed(); }, { label: 'Thinking' }), cls: 'wrap-control' }),
      m.vision && !away ? row({ label: 'Images', desc: 'Let this model look at pictures you attach.', control: switchControl(s.vision !== false, (v) => { s.vision = v; changed(); }, 'Images') }) : null,
      h('div', { class: 'row stack' }, h('div', { class: 'row-text' }, h('div', { class: 'row-label' }, 'System prompt'), h('div', { class: 'row-desc' }, 'Instructions this model follows in new chats.')), prompt),
    ]),
    group('Sampling', sliders.map(({ spec, sl }) => row({ label: spec.label, desc: spec.desc, control: sl, cls: 'wrap-control' })), { action: reset }),
    removeGroup,
    h('div', { class: 'settings-foot' }, note, h('div', { class: 'grow' }), cancel, save));
}

function modelsPage(ctx, sub) {
  if (sub && sub.startsWith('model:')) return modelSettingsView(ctx, sub.slice(6));
  refreshModels();
  return h('div', {}, pageHead('Models'), modelsInstalled(ctx));
}

// ---- Memory ---------------------------------------------------------------------------------

/** Settings → Memory shows notes saved by the user. */
function memoryPage(ctx) {
  const summary = h('div', { class: 'row-desc', 'aria-live': 'polite' }, 'Loading…');
  const openBtn = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, 'View and edit');
  const recentBody = h('div', { class: 'group-body' });
  const recentGroup = h('section', { class: 'group', hidden: true }, h('div', { class: 'group-label' }, h('span', {}, MEMORY_T.recent)), recentBody);
  let seq = 0;
  async function load() {
    const mine = ++seq;
    try {
      const memory = await loadMemory('app');
      if (mine !== seq) return;
      const line = memoryLine(memory);
      const learning = state.status?.memory?.learning === true;
      summary.textContent = [line || 'Nothing is remembered yet.', learning ? MEMORY_T.learning : ''].filter(Boolean).join(' ');
      const recent = recentOf(memory, 6);
      recentGroup.hidden = !recent.length;
      recentBody.replaceChildren(...recent.map((r) => row({
        label: h('div', { class: 'row-label' }, r.verb, r.subject ? h('span', { class: 'mem-set-subject' }, ` · ${r.subject}`) : null),
        desc: h('div', { class: 'row-desc' }, r.fact ? h('div', {}, r.fact) : null,
          h('div', { class: 'mem-set-from' }, [r.from ? `From “${r.from}”` : '', r.at ? timeAgo(r.at) : ''].filter(Boolean).join(' · '))),
      })));
    } catch (err) {
      if (mine !== seq) return;
      summary.textContent = err.message;
    }
  }
  openBtn.addEventListener('click', () => openMemory({ scope: 'app', onChange: load }));
  let version = state.status?.memory?.version;
  let learning = state.status?.memory?.learning;
  ctx.watch('status', () => {
    const m = state.status?.memory || {};
    if (m.version === version && m.learning === learning) return;
    version = m.version;
    learning = m.learning;
    load();
  });
  load();
  return h('div', {}, pageHead('Memory'),
    group('Memory', [
      row({ label: 'Remember across chats', desc: 'Use the notes you save when answering. If you turn this off, Oracle keeps your notes on this PC for later.', control: settingSwitch('memory', 'Remember across chats') }),
    ]),
    group('What Oracle remembers', [row({ label: MEMORY_T.appTitle, desc: summary, control: openBtn })],
      { note: 'Each project also has a memory of its own, on the project’s page. All chats in that project share it.' }),
    recentGroup);
}

function toolsPage() {
  return h('div', {}, pageHead('Tools'),
    group('Web search', [
      row({ label: 'Allow web search', desc: 'Oracle sends words from your message to Bing and may try Wikipedia. Turn this off to stop searches in all chats.', control: settingSwitch('webSearch', 'Allow web search') }),
      row({ label: 'On in new chats', desc: 'When allowed, start new chats with web search on. Use the + menu beside your message to change it for one chat.', control: settingSwitch('webSearchDefault', 'Web search on in new chats') }),
    ], { note: 'Turn search off before sending private details. Project chats, picture messages and spoken messages skip search.' }));
}

function remindersPage(ctx) {
  return h('div', {}, pageHead('Reminders'),
    group('On this computer', [
      row({ label: 'Allow new reminders', desc: 'Type “/remind 15m Check the oven” in any chat. Use s, m, h or d for seconds, minutes, hours or days. Existing reminders stay scheduled if you turn this off.', control: settingSwitch('reminders', 'Allow new reminders') }),
      row({ label: 'Include local time', desc: 'Tell your model the date and time of your messages.', control: settingSwitch('tellTime', 'Include local time') }),
    ]), ...remindersSettings(ctx, { row }));
}

// ---- llama.cpp ------------------------------------------------------------------------------

/**
 * One `llama-server --list-devices` line in plain words:
 * "CUDA0: NVIDIA GeForce RTX 4070 (12281 MiB, 11034 MiB free)" -> name "NVIDIA GeForce RTX 4070",
 * detail "12 GB · 10.8 GB free · CUDA". Lines in another format are shown as they are.
 */
export function describeDevice(line) {
  const m = /^\s*([A-Za-z]+)(\d*)\s*:\s*(.+?)\s*\(\s*(\d+)\s*MiB\s*,\s*(\d+)\s*MiB\s+free\s*\)\s*$/i.exec(line || '');
  if (!m) return { name: String(line || '').trim(), detail: '' };
  const MiB = 1024 * 1024;
  const api = { cuda: 'CUDA', vulkan: 'Vulkan', rocm: 'ROCm', hip: 'ROCm', sycl: 'SYCL', metal: 'Metal', cpu: 'CPU' }[m[1].toLowerCase()] || m[1];
  return { name: m[3], detail: `${fmtGB(Number(m[4]) * MiB)} · ${fmtGB(Number(m[5]) * MiB)} free · ${api}` };
}

function enginePage(ctx) {
  const box = h('div', {});
  function draw() {
    const { engine = {}, model = {}, hardware = {} } = state.status || {};
    const label = [engine.version || engine.state, BACKEND_LABELS[engine.backend] || engine.backend].filter(Boolean).join(' · ');
    const manage = h('button', { class: 'btn btn-secondary btn-sm', type: 'button' }, 'Models');
    manage.addEventListener('click', () => ctx.show('models'));
    box.replaceChildren(pageHead('llama.cpp'),
      h('p', { class: 'page-intro' }, 'Oracle Java uses the local engine on this computer. Selecting a model loads it for chat.'),
      group('Local engine', [
        row({ label, desc: engine.message || engine.path || 'Local model server' }),
        row({ label: model.name || 'Choose a model', desc: model.message || model.state, control: manage }),
        row({ label: 'This computer', desc: hardware.text || '' })
      ]));
  }
  draw();
  ctx.watch('status', draw);
  return box;
}

// ---- Logs -----------------------------------------------------------------------------------

/** The log viewer's toolbar and text box (Settings → Logs, and "Show details" in first-run setup). */
function logsView(cleanup, first = 'server') {
  let source = first;
  const pre = h('pre', { class: 'logs-box scroll', tabindex: '0', 'aria-label': 'Log' }, 'Loading…');
  const seg = h('span', { class: 'row-label' }, 'Oracle Java');
  const copy = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, icon('copy', 14), 'Copy');
  copy.addEventListener('click', async () => {
    if (await copyText(pre.textContent)) toast('Log copied', { kind: 'success' });
  });
  const live = h('span', { class: 'live' }, h('span', { class: 'dot ok pulse' }), 'Updating live');
  async function load(force = false) {
    if (document.hidden && !force) return;
    const atBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 24;
    try {
      const text = await api.get(`/api/logs?source=${source}&tail=500`);
      const t = typeof text === 'string' ? text : JSON.stringify(text, null, 2);
      if (pre.textContent !== t) {
        pre.textContent = t || 'Nothing here yet.';
        if (atBottom || force) pre.scrollTop = pre.scrollHeight;
      }
      live.hidden = false;
    } catch (err) {
      pre.textContent = err.message;
      live.hidden = true;
    }
  }
  load(true);
  const timer = setInterval(() => load(), 2000);
  cleanup(() => clearInterval(timer));
  // People paste logs into public bug reports: say what is in them before they copy.
  const note = h('p', { class: 'logs-note' }, `The log can contain your ${hostIsMac() ? 'Mac' : 'Windows'} user name, folder names, network addresses and device names. Read it through before posting it publicly.`);
  return [h('div', { class: 'logs-toolbar' }, seg, copy, live), pre, note];
}

function logsPage(ctx) {
  return h('div', { class: 'logs-page' }, pageHead('Logs'), ...logsView(ctx.cleanup));
}

/** The logs in a dialog of their own, for places where Settings can't be opened (first-run setup). */
export function openLogsDialog({ source = 'app' } = {}) {
  const cleanups = [];
  const close = iconButton('x', 'Close', { tip: 'Close', kbd: 'Esc' });
  const el = h('div', { class: 'dialog logs-dialog', 'aria-labelledby': 'logs-dialog-title' },
    h('div', { class: 'logs-dialog-head' }, h('h2', { id: 'logs-dialog-title' }, 'Logs'), close),
    ...logsView((f) => cleanups.push(f), source));
  const modal = openModal(el, { onClose: () => cleanups.forEach((f) => f()), initialFocus: close });
  close.addEventListener('click', () => modal.close());
  return modal;
}

// ---- About ----------------------------------------------------------------------------------

function aboutPage(ctx) {
  const app = state.status?.app || {};
  return h('div', {}, pageHead('About'),
    h('div', { class: 'about' }, h('div', { class: 'about-brand' }, mark(36), h('span', { class: 'wordmark' }, 'Oracle Java')), h('div', { class: 'about-version' }, 'Version ' + app.version)),
    h('p', { class: 'page-intro' }, 'This page and the desktop app share chats and local model settings. Use this page for projects, saved notes and artifacts. Oracle Java v1.1 uses your existing Java v1 data.'),
    group('Runtime', [
      row({ label: 'Java ' + app.runtime, desc: app.bits + '-bit' }),
      row({ label: 'Local API', desc: location.origin + '/v1', control: copyButton(() => location.origin + '/v1') }),
      row({ label: 'Default data folder', desc: '%LOCALAPPDATA%\\Oracle-Java-v1' }),
    ]));
}

const PAGES = {
  general: generalPage,
  appearance: appearancePage,
  personality: personalityPage,
  models: modelsPage,
  tools: toolsPage,
  council: (ctx, sub) => councilPage(ctx, sub, { row, group, pageHead, selectControl, saveSettings, settingSwitch }),
  folders: (ctx) => foldersPage(ctx, { row, group, pageHead, selectControl, saveSettings }),
  memory: memoryPage,
  learning: (ctx) => lessonsPage(ctx, { row, group, pageHead, selectControl, saveSettings }),
  reminders: remindersPage,
  engine: enginePage,
  logs: logsPage,
  about: aboutPage,
};

/** A tab that needs a part of Oracle this PC doesn't have (Status.features) is left out. */
const tabShown = (t) => !t.feature || (Array.isArray(state.status?.features) && state.status.features.includes(t.feature));

// ---------------------------------------------------------------------------------------------
// Dialog
// ---------------------------------------------------------------------------------------------

/**
 * Open (or switch) the settings dialog. tab: one of TABS ids or '' (phone: the list).
 * navigate(tab, sub) is called when the user moves inside settings; onClose when it closes.
 */
export function openSettings(tab, sub, { navigateTo, onClose }) {
  if (!dlg) {
    // Leaving a page with changes that weren't saved asks first (see ctx.guard in showPage).
    // One question at a time, however many ways of leaving are tried while it is open.
    let asking = null;
    const mayLeave = async () => {
      if (!dlg?.guard) return true;
      const guard = dlg.guard;
      asking = asking || Promise.resolve(guard()).finally(() => { asking = null; });
      const ok = await asking;
      // Answered: whoever asked leaves the page now, and nothing on the way out asks again.
      if (ok && dlg?.guard === guard) dlg.guard = null;
      return ok;
    };
    const go = async (t, s) => { if (await mayLeave()) navigateTo(t, s || ''); };
    const done = h('button', { type: 'button', class: 'btn btn-ghost settings-done' }, 'Done');
    // The tab list holds the tabs and nothing else; one of them is in the Tab order, the arrow
    // keys move between them.
    const tablist = h('div', { class: 'settings-tabs', role: 'tablist', 'aria-orientation': 'vertical', 'aria-labelledby': 'settings-title' });
    const nav = h('nav', { class: 'settings-nav', 'aria-label': 'Settings' },
      h('div', { class: 'settings-nav-head' }, h('h2', { id: 'settings-title' }, 'Settings'), done), tablist);
    const tabs = {};
    for (const t of TABS.filter(tabShown)) {
      const b = h('button', { type: 'button', class: 'settings-tab', role: 'tab', id: `settings-tab-${t.id}`, 'aria-selected': 'false', 'aria-controls': 'settings-panel', 'data-tab': t.id },
        icon(t.icon, 16), h('span', {}, tabLabel(t)), icon('chevronRight', 16, 'chev'));
      b.addEventListener('click', () => go(t.id, ''));
      tabs[t.id] = b;
      tablist.appendChild(b);
    }
    tablist.addEventListener('keydown', (e) => {
      const list = Object.values(tabs);
      const i = list.indexOf(document.activeElement);
      if (i < 0) return;
      let next = null;
      if (e.key === 'ArrowDown') next = list[(i + 1) % list.length];
      else if (e.key === 'ArrowUp') next = list[(i - 1 + list.length) % list.length];
      else if (e.key === 'Home') next = list[0];
      else if (e.key === 'End') next = list[list.length - 1];
      if (!next) return;
      e.preventDefault();
      next.focus();
    });
    // Desktop: an X in each page's title row. Phone: "‹ Settings" (or "‹ Models") and "Done" in a bar.
    const closeBtn = iconButton('x', 'Close settings', { cls: 'settings-close', tip: 'Close', kbd: 'Esc' });
    const backLabel = h('span', {}, 'Settings');
    const back = h('button', { type: 'button', class: 'btn btn-ghost sheet-back' }, icon('chevronLeft', 18), backLabel);
    const pageDone = h('button', { type: 'button', class: 'btn btn-ghost settings-done' }, 'Done');
    const sheetHead = h('div', { class: 'settings-sheet-head' }, back, pageDone);
    const page = h('div', { class: 'settings-page scroll', role: 'tabpanel', id: 'settings-panel' });
    page.addEventListener('scroll', () => page.classList.toggle('is-scrolled', page.scrollTop > 2), { passive: true });
    // Pages that finish loading later rebuild their title row: keep the close button in it.
    new MutationObserver(() => {
      const head = page.querySelector('.page-head');
      if (head && closeBtn.parentNode !== head) head.appendChild(closeBtn);
    }).observe(page, { childList: true, subtree: true });
    const main = h('div', { class: 'settings-main' }, page);
    const el = h('div', { class: 'settings', 'aria-labelledby': 'settings-title' }, nav, main);
    const modal = openModal(el, {
      onClose: () => {
        dlg?.cleanupPage();
        dlg = null;
        onClose();
      },
      canClose: mayLeave, // Esc and a click outside ask too
      initialFocus: () => (isPhone() ? (dlg?.tab ? back : done) : tabs[dlg?.tab]) || closeBtn,
    });
    closeBtn.addEventListener('click', () => modal.requestClose());
    done.addEventListener('click', () => modal.requestClose());
    pageDone.addEventListener('click', () => modal.requestClose());
    back.addEventListener('click', () => {
      // Inside a model's settings, "back" goes to the Models list; otherwise to the settings list.
      if (dlg?.tab === 'models' && dlg.sub.startsWith('model:')) go('models', '');
      else go('', '');
    });
    dlg = {
      modal, el, nav, tabs, page, back, backLabel, sheetHead, closeBtn, go, mayLeave, tab: null, sub: null, guard: null, cleanups: [],
      cleanupPage() { this.guard = null; this.cleanups.forEach((f) => f()); this.cleanups = []; },
    };
  }
  showPage(tab, sub, navigateTo);
}

function showPage(tab, sub, navigateTo) {
  const d = dlg;
  const phone = isPhone();
  if (!tab && !phone) tab = 'general';
  d.el.classList.toggle('show-page', !!tab);
  const first = Object.keys(d.tabs)[0];
  for (const [id, b] of Object.entries(d.tabs)) {
    b.setAttribute('aria-selected', String(id === tab));
    b.tabIndex = id === (tab || first) ? 0 : -1;
  }
  if (d.tabs[tab]) d.page.setAttribute('aria-labelledby', d.tabs[tab].id);
  if (d.tab === tab && d.sub === sub && d.page.firstChild) return;
  d.cleanupPage();
  d.tab = tab;
  d.sub = sub || '';
  if (!tab) { d.page.replaceChildren(); return; }
  d.backLabel.textContent = tab === 'models' && d.sub.startsWith('model:') ? 'Models' : 'Settings';
  const fn = (TABS.some((t) => t.id === tab && tabShown(t)) && PAGES[tab]) || PAGES.general;
  const ctx = {
    /** Go to another settings page; asks first when this page has changes that weren't saved. */
    show: (t, s) => d.go(t, s),
    /** Go there without asking (the page saved, or the owner chose to drop the changes). */
    leave: (t, s) => { d.guard = null; navigateTo(t, s || ''); },
    watch: (keys, f) => d.cleanups.push(on(keys, f)),
    cleanup: (f) => d.cleanups.push(f),
    /** f() resolves true when the page may be left (nothing unsaved, saved now, or discarded). */
    guard: (f) => { d.guard = f; },
  };
  const content = fn(ctx, d.sub);
  // The close button lives in the page's title row (centred on the title, sticky with it).
  const head = content.querySelector('.page-head');
  if (head) head.appendChild(d.closeBtn);
  const scroll = d.page.scrollTop;
  const sameTab = d.page.dataset.tab === tab && !sub;
  d.page.dataset.tab = tab;
  d.page.replaceChildren(...(phone ? [d.sheetHead, content] : [content]));
  d.page.scrollTop = sameTab ? scroll : 0;
  d.page.classList.toggle('is-scrolled', d.page.scrollTop > 2);
}
