// Settings: a centred dialog with a left nav on desktop; a full-screen sheet with a grouped list on
// phones. Pages: General, Models (installed, per-model settings, folders, Download), Connect
// iPhone (called Devices on other devices), Remote access, llama.cpp, Logs, About.
//
// On a paired device (not the PC itself) the controls only the PC may use are left out, with one
// short line saying where to change them instead (see access.js for the list).
import { api } from '../api.js';
import { h, icon, mark, iconButton, switchControl, segmented, progressBar, fmtBytes, fmtGB, timeAgo, copyText, pct, isPhone, metaLine, fitInfo } from './dom.js';
import { state, set, on, navigate } from './store.js';
import { openModal, openMenu, confirmDialog, promptDialog } from './overlay.js';
import { toast } from './toasts.js';
import { refreshModels, unloadModel, sortedModels } from './modelpicker.js';
import { onPC, canManageDevice, reachableFromOtherDevices, PC_ONLY_NOTE, PC_ONLY_SETTINGS } from './access.js';
import { openApiKeyDialog } from './apikey.js';

const REPO_URL = 'https://github.com/ExNihilo34/oracle';
const DOCS_URL = 'https://github.com/ExNihilo34/oracle/tree/main/docs';
const VC_REDIST_URL = 'https://aka.ms/vc14/vc_redist.x64.exe';

export const TABS = [
  { id: 'general', label: 'General', icon: 'sliders' },
  { id: 'models', label: 'Models', icon: 'cube' },
  { id: 'iphone', label: 'Connect iPhone', remoteLabel: 'Devices', icon: 'phone' },
  { id: 'remote', label: 'Remote access', icon: 'globe' },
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

async function saveSettings(patch) {
  const prev = state.settings || {};
  const next = { ...prev, ...patch };
  set({ settings: next });
  try {
    const saved = await api.put('/api/settings', next);
    if (saved && typeof saved === 'object') set({ settings: saved });
  } catch (err) {
    set({ settings: prev });
    toast(err.message, { kind: 'error' });
    throw err;
  }
}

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

  const openAs = segmented([{ value: 'app', label: 'App window' }, { value: 'browser', label: 'Browser tab' }], s.openAs || 'app',
    (v) => saveSettings({ openAs: v }).catch(() => openAs.setValue(state.settings?.openAs || 'app')), { label: 'Open Oracle as' });

  const el = h('div', {}, pageHead('General'),
    group('Profile', [row({ label: 'Your name', id: 'set-name', desc: 'Used in the greeting on a new chat.', control: nameInput, cls: 'wrap-control' })]),
    group('On your PC', [
      isRemoteClient() ? null : row({ label: 'Start with Windows', desc: 'Oracle starts quietly when you sign in, so it’s ready in seconds.', control: settingSwitch('startAtLogin', 'Start with Windows') }),
      row({ label: 'Open chat at startup', desc: 'Show the chat window when Oracle starts.', control: settingSwitch('openChatOnStartup', 'Open chat at startup') }),
      row({ label: 'Open Oracle as', desc: 'An app window has no browser toolbars.', control: openAs, cls: 'wrap-control' }),
    ], { note: isRemoteClient() ? pcOnlyNote('You can change “Start with Windows” on the PC running Oracle.') : undefined }),
    group('Chat', [
      row({ label: 'Enter to send', desc: s.sendWithEnter === false ? 'Press Ctrl+Enter to send. Enter adds a new line.' : 'Shift+Enter adds a new line.', control: switchControl(s.sendWithEnter !== false, (v, sw) => {
        saveSettings({ sendWithEnter: v }).then(() => { sw.closest('.row').querySelector('.row-desc').textContent = v ? 'Shift+Enter adds a new line.' : 'Press Ctrl+Enter to send. Enter adds a new line.'; }).catch(() => sw.setAttribute('aria-checked', String(!v)));
      }, 'Enter to send') }),
      row({ label: 'Background animation', desc: 'Faint falling glyphs on the sign-in and setup screens.', control: settingSwitch('digitalRain', 'Background animation') }),
    ]));

  if (isRemoteClient()) {
    const out = h('button', { type: 'button', class: 'btn btn-danger btn-sm' }, icon('logout', 14), 'Sign out');
    out.addEventListener('click', async () => {
      const ok = await confirmDialog({ title: 'Sign out of this device?', message: 'You’ll need a new pairing code from your PC to use Oracle here again.', confirm: 'Sign out', danger: true });
      if (!ok) return;
      try { await api.post('/api/logout', {}); } catch { /* signed out anyway */ }
      location.hash = '';
      location.reload();
    });
    el.appendChild(group('This device', [row({ label: state.auth.device?.name || 'This device', desc: 'Connected to your PC with a pairing code.', control: out })]));
  }
  return el;
}

// ---- Models ---------------------------------------------------------------------------------

function modelMeta(m, cls = 'model-meta') {
  return metaLine(m, { cls, params: true });
}

function stateBadge(m, cur) {
  const isCur = m.id === cur.id;
  const st = isCur ? cur.state : m.state;
  if (st === 'loaded') return h('span', { class: 'badge accent' }, 'Loaded');
  if (st === 'loading') return h('span', { class: 'badge warning tnum' }, `Loading ${pct(isCur ? cur.progress : m.progress)}`);
  if (st === 'failed') return h('span', { class: 'badge danger' }, 'Failed');
  if (st === 'sleeping') return h('span', { class: 'badge' }, 'Sleeping');
  return null;
}

function modelsInstalled(ctx) {
  const models = state.models?.models;
  if (!models) return h('div', { class: 'page-loading' }, h('div', { class: 'skeleton-block', style: { height: '64px' } }), h('div', { class: 'skeleton-block', style: { height: '64px' } }));
  const cur = state.status?.model || {};
  const rows = sortedModels(models).map((m) => row({
    label: h('div', { class: 'model-row-name' }, h('span', {}, m.name), stateBadge(m, cur)),
    desc: h('div', {}, modelMeta(m), m.usable === false && m.problem ? h('div', { class: 'model-problem' }, m.problem) : null),
    control: icon('chevronRight', 16, 'chev'),
    cls: m.usable === false || m.fit === 'too-big' ? 'is-muted' : '',
    onClick: () => ctx.show('models', `model:${m.id}`),
  }));
  const s = state.settings || {};
  const folders = Array.isArray(s.modelFolders) ? s.modelFolders : [];
  const addInput = h('input', { class: 'input mono', type: 'text', placeholder: 'Add a folder, e.g. D:\\AI\\Models', 'aria-label': 'Folder path', spellcheck: 'false' });
  const addBtn = h('button', { type: 'submit', class: 'btn btn-secondary' }, 'Add');
  const addForm = h('form', { class: 'add-row' }, addInput, addBtn);
  addForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const v = addInput.value.trim();
    if (!v) return;
    if (folders.includes(v)) { toast('That folder is already in the list.', { kind: 'info' }); return; }
    try {
      await saveSettings({ modelFolders: [...folders, v] });
      api.post('/api/models/rescan', {}).catch(() => {});
      toast('Folder added. Looking for models…', { kind: 'success' });
      ctx.rerender();
    } catch { /* toast shown */ }
  });
  const folderRows = folders.map((f) => row({
    label: h('div', { class: 'folder-path', title: f }, f),
    control: iconButton('x', `Remove ${f}`, { size: 16, cls: 'sm', tip: 'Remove folder', onClick: async () => {
      try { await saveSettings({ modelFolders: folders.filter((x) => x !== f) }); ctx.rerender(); } catch { /* toast shown */ }
    } }),
  }));
  const rescan = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, icon('refresh', 14), 'Rescan');
  rescan.addEventListener('click', async () => {
    try {
      await api.post('/api/models/rescan', {});
      toast('Looking for new models…', { kind: 'info' });
      setTimeout(refreshModels, 1200);
    } catch (err) { toast(err.message, { kind: 'error' }); }
  });
  const idle = selectControl([
    { value: 0, label: 'Never' }, { value: 10, label: 'After 10 minutes' }, { value: 30, label: 'After 30 minutes' }, { value: 60, label: 'After 1 hour' },
  ], s.idleUnloadMinutes || 0, (v) => saveSettings({ idleUnloadMinutes: Number(v) }).catch(() => {}), 'Free GPU memory when idle');
  // Adding a folder is PC-only (a folder is something the PC opens); removing one works anywhere.
  const pc = !isRemoteClient();
  const folderNote = 'Oracle looks for .gguf files in these folders. It never changes or deletes your own files.';
  let folderGroup;
  if (pc) folderGroup = group('Model folders', [...folderRows, h('div', { class: 'row' }, addForm)], { action: rescan, note: folderNote });
  else if (folderRows.length) folderGroup = group('Model folders', folderRows, { action: rescan, note: pcOnlyNote(`${folderNote} You can add folders on the PC running Oracle.`) });
  else folderGroup = pcOnlySection('Model folders', 'You can add folders on the PC running Oracle.', { action: rescan });
  return h('div', {},
    group('On this PC', rows.length ? rows : [row({ label: 'No models yet', desc: pc ? 'Download one from the Download tab, or add a folder with .gguf files below.' : 'Download one from the Download tab.' })]),
    folderGroup,
    group('Memory', [
      row({ label: 'Load the last model at startup', desc: 'So you can chat right after turning on your PC.', control: settingSwitch('autoLoadLastModel', 'Load the last model at startup') }),
      row({ label: 'Free GPU memory when idle', desc: 'Unload the model when Oracle hasn’t been used for a while.', control: idle }),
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
  if (!m) return h('div', {}, pageHead('Model', { back: backBtn }), errorBox('This model is no longer on your PC.', () => ctx.show('models')));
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
  const note = h('span', { class: 'foot-note' }, m.state === 'loaded' ? 'Saving reloads the model.' : 'Changes apply the next time the model loads.');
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

  cancel.addEventListener('click', () => ctx.show('models'));
  save.addEventListener('click', async () => {
    save.disabled = true;
    try {
      await api.post('/api/models/settings', { id: m.id, settings: cleaned() });
      toast(m.state === 'loaded' ? `Saved. Reloading ${m.name}…` : 'Saved', { kind: 'success' });
      await refreshModels();
      ctx.show('models');
    } catch (err) {
      toast(err.message, { kind: 'error' });
      changed();
    }
  });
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
        ctx.show('models');
      } catch (err) { toast(err.message, { kind: 'error' }); }
    });
    removeGroup = group('', [row({ label: 'Delete this model', desc: `Frees ${fmtBytes(m.sizeBytes)}. You can download it again later.`, control: del })]);
  }

  return h('div', {},
    pageHead(m.name, { back: backBtn, titleAttr: m.name }),
    modelMeta(m, 'page-intro meta-line'),
    m.usable === false && m.problem ? h('div', { class: 'warn-card', role: 'note' }, icon('warning', 16), h('div', {}, m.problem)) : null,
    group('Performance', [
      row({ label: 'Context size', desc: 'How much of the conversation the model can see at once. Bigger uses more memory.', control: selectControl(ctxOptions, s.contextSize ?? 0, (v) => { s.contextSize = Number(v); changed(); }, 'Context size') }),
      row({ label: 'GPU layers', desc: 'How much of the model runs on the graphics card. Auto fits it for you.', control: h('div', { style: { display: 'flex', gap: '8px' } }, layersInput, gpuSelect) }),
    ]),
    group('Behavior', [
      row({ label: 'Thinking', desc: 'Let models that support it think before answering.', control: segmented([{ value: '', label: 'Auto' }, { value: 'on', label: 'On' }, { value: 'off', label: 'Off' }], s.thinking === 'auto' ? '' : (s.thinking || ''), (v) => { s.thinking = v; changed(); }, { label: 'Thinking' }), cls: 'wrap-control' }),
      m.vision ? row({ label: 'Images', desc: 'Let this model look at pictures you attach.', control: switchControl(s.vision !== false, (v) => { s.vision = v; changed(); }, 'Images') }) : null,
      h('div', { class: 'row stack' }, h('div', { class: 'row-text' }, h('div', { class: 'row-label' }, 'System prompt'), h('div', { class: 'row-desc' }, 'Instructions this model follows in new chats.')), prompt),
    ]),
    group('Sampling', sliders.map(({ spec, sl }) => row({ label: spec.label, desc: spec.desc, control: sl, cls: 'wrap-control' })), { action: reset }),
    removeGroup,
    h('div', { class: 'settings-foot' }, note, h('div', { class: 'grow' }), cancel, save));
}

function modelsDownload(ctx) {
  const field = h('input', { class: 'input mono', type: 'text', placeholder: 'user/repo:QUANT', 'aria-label': 'Hugging Face model', spellcheck: 'false', autocapitalize: 'off' });
  const btn = h('button', { type: 'submit', class: 'btn btn-secondary' }, icon('download', 14), 'Download');
  const form = h('form', { class: 'add-row' }, field, btn);
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const id = field.value.trim();
    if (!id) { field.focus(); return; }
    try {
      await api.post('/api/models/download', { id });
      field.value = '';
      toast('Download started', { kind: 'success' });
    } catch (err) { toast(err.message, { kind: 'error' }); }
  });
  const grid = h('div', { class: 'cards' });
  // The by-name field is for people who know Hugging Face; it stays folded away under the catalog.
  const advancedBody = h('div', { id: 'dl-by-name', hidden: true },
    group('', [h('div', { class: 'row stack' }, form)], {
      note: h('span', {}, 'Paste a GGUF model as user/repo:QUANT, for example ', h('span', { class: 'example' }, 'unsloth/gemma-4-12b-it-GGUF:Q4_K_M'), '.'),
    }));
  const toggle = h('button', { type: 'button', class: 'disclosure', 'aria-expanded': 'false', 'aria-controls': 'dl-by-name' },
    icon('chevronRight', 14), 'Advanced: download by name');
  toggle.addEventListener('click', () => {
    const open = toggle.getAttribute('aria-expanded') !== 'true';
    toggle.setAttribute('aria-expanded', String(open));
    advancedBody.hidden = !open;
    if (open) field.focus();
  });
  const box = h('div', {},
    h('div', { class: 'group-label' }, h('span', {}, 'Recommended for this PC')),
    grid,
    h('div', { class: 'advanced' }, toggle, advancedBody));
  let catalog = null;
  let failed = '';
  const renderGrid = () => {
    grid.replaceChildren();
    if (failed) { grid.appendChild(errorBox(failed, load)); return; }
    if (!catalog) { for (let i = 0; i < 4; i++) grid.appendChild(h('div', { class: 'skeleton-block', style: { height: '164px' } })); return; }
    const downloads = state.status?.downloads || [];
    for (const c of catalog) {
      const dl = downloads.find((d) => d.id === c.id);
      let action;
      if (dl && dl.state === 'downloading') {
        const frac = dl.total ? dl.done / dl.total : 0;
        const cancel = iconButton('x', `Cancel download of ${c.name}`, { size: 16, cls: 'sm', tip: 'Cancel download' });
        cancel.addEventListener('click', () => api.post('/api/models/download/cancel', { id: c.id }).catch((err) => toast(err.message, { kind: 'error' })));
        action = h('div', { class: 'dl-progress' },
          h('div', { class: 'card-progress' },
            h('div', { class: 'card-progress-text' }, h('span', {}, `${fmtBytes(dl.done)} of ${fmtBytes(dl.total || c.sizeBytes)}`), h('span', {}, pct(frac))),
            progressBar(frac)),
          cancel);
      } else if (c.installed || (dl && dl.state === 'done')) {
        action = h('span', { class: 'installed-label' }, icon('check', 14), 'On this PC');
      } else {
        const tooBig = fitInfo(c).blocked;
        const b = h('button', { type: 'button', class: 'btn btn-secondary btn-sm', disabled: tooBig, 'data-tip': tooBig ? 'This model needs more memory than this PC has.' : undefined }, icon('download', 14), 'Download');
        b.addEventListener('click', async () => {
          b.disabled = true;
          try { await api.post('/api/models/download', { id: c.id }); } catch (err) { toast(err.message, { kind: 'error' }); b.disabled = false; }
        });
        action = b;
      }
      const meta = h('div', { class: 'card-meta' }, h('span', { class: 'mono' }, fmtBytes(c.sizeBytes)));
      const fit = fitInfo(c);
      grid.appendChild(h('article', { class: 'card' },
        h('div', { class: 'card-title' }, h('span', {}, c.name), c.params ? h('span', { class: 'card-params' }, c.params) : null),
        h('p', { class: 'card-desc' }, c.description || ''),
        fit.text ? h('div', { class: `fit-label ${fit.cls}`, title: fit.detail || undefined }, h('span', { class: 'dot' }), fit.text) : null,
        h('div', { class: 'card-foot' }, dl && dl.state === 'downloading' ? null : meta, action)));
    }
  };
  async function load() {
    failed = '';
    renderGrid();
    try { catalog = await api.get('/api/catalog'); } catch (err) { failed = err.message; }
    renderGrid();
  }
  load();
  let lastKey = '';
  ctx.watch('status', () => {
    const key = JSON.stringify((state.status?.downloads || []).map((d) => [d.id, d.state, d.done]));
    if (key === lastKey) return;
    const finished = lastKey && (state.status?.downloads || []).some((d) => d.state === 'done');
    lastKey = key;
    if (finished) { refreshModels(); api.get('/api/catalog').then((c) => { catalog = c; renderGrid(); }).catch(() => {}); } else renderGrid();
  });
  return box;
}

function modelsPage(ctx, sub) {
  if (sub && sub.startsWith('model:')) return modelSettingsView(ctx, sub.slice(6));
  const view = sub === 'download' ? 'download' : 'installed';
  const seg = segmented([{ value: 'installed', label: 'Installed' }, { value: 'download', label: 'Download' }], view, (v) => ctx.show('models', v === 'download' ? 'download' : ''), { label: 'Models view' });
  const body = view === 'download' ? modelsDownload(ctx) : modelsInstalled(ctx);
  seg.classList.add('models-view');
  if (view === 'installed') {
    ctx.watch('models', () => ctx.rerender());
    const modelKey = () => {
      const m = state.status?.model || {};
      return `${m.id}|${m.state}|${Math.round((m.progress || 0) * 20)}`;
    };
    let last = modelKey();
    ctx.watch('status', () => {
      const key = modelKey();
      if (key !== last) { last = key; ctx.rerender(); }
    });
    if (ctx.firstRender) refreshModels(); // once per visit; re-renders reuse the list
  }
  return h('div', {}, pageHead('Models'), h('div', { class: 'page-tabs' }, seg), body);
}

// ---- Connect iPhone (on the PC) / Devices (on other devices) ---------------------------------

const KIND_LABELS = { app: 'Oracle app', api: 'Other app', browser: 'Browser' };

/**
 * The "Paired devices" group, loaded from the PC. On the PC every device has Rename and Remove;
 * on a paired device only its own entry does (the PC refuses the others). box.reload() loads it again.
 */
function pairedDevices() {
  const box = h('div', {});
  async function load() {
    box.replaceChildren(group('Paired devices', [h('div', { class: 'row' }, h('div', { class: 'row-text' }, h('div', { class: 'skeleton-line', style: { width: '40%' } }), h('div', { class: 'skeleton-line', style: { width: '60%', height: '8px', marginTop: '10px' } })))]));
    let devices;
    try { devices = await api.get('/api/devices'); } catch (err) { box.replaceChildren(errorBox(err.message, load)); return; }
    devices = [...devices].sort((a, b) => (b.current ? 1 : 0) - (a.current ? 1 : 0));
    const rows = devices.map((d) => {
      const kind = KIND_LABELS[d.kind] || KIND_LABELS.browser;
      const label = h('div', { class: 'model-row-name' }, h('span', {}, d.name), d.current ? h('span', { class: 'badge accent' }, 'This device') : null);
      const desc = `${kind} · last used ${timeAgo(d.lastSeen || d.createdAt)}`;
      if (!canManageDevice(state.auth, d)) return row({ label, desc, cls: 'device-row' });
      const more = iconButton('more', `Options for ${d.name}`, { size: 16, cls: 'sm', tip: 'Options' });
      more.addEventListener('click', () => openMenu(more, [
        { label: 'Rename', icon: 'pencil', onSelect: async () => {
          const name = await promptDialog({ title: 'Rename device', label: 'Name', value: d.name });
          if (!name) return;
          try { await api.patch(`/api/devices?id=${encodeURIComponent(d.id)}`, { name }); load(); } catch (err) { toast(err.message, { kind: 'error' }); }
        } },
        { sep: true },
        { label: 'Remove', icon: 'trash', danger: true, onSelect: async () => {
          const ok = await confirmDialog({ title: `Remove ${d.name}?`, message: d.current ? 'This device will be signed out right away.' : 'It will need a new pairing code to use Oracle again.', confirm: 'Remove', danger: true });
          if (!ok) return;
          try { await api.del(`/api/devices?id=${encodeURIComponent(d.id)}`); toast(`${d.name} removed`, { kind: 'success' }); if (d.current) location.reload(); else load(); } catch (err) { toast(err.message, { kind: 'error' }); }
        } },
      ], { placement: 'bottom-end', title: d.name }));
      return row({ label, desc, control: more, cls: 'device-row' });
    });
    const others = devices.some((d) => !canManageDevice(state.auth, d));
    box.replaceChildren(group('Paired devices', rows.length ? rows : [row({ label: 'No devices yet', desc: 'Devices you connect with a code appear here.' })],
      { note: others ? pcOnlyNote('Other devices can be renamed or removed on the PC running Oracle.') : undefined }));
  }
  load();
  box.reload = load;
  return box;
}

/** On a phone or another computer: nothing to scan here, just this connection and the device list. */
function devicesPage() {
  const ua = navigator.userAgent;
  const what = /iPhone|iPod/.test(ua) ? 'this iPhone' : /iPad/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1) ? 'this iPad' : 'this device';
  const here = state.auth?.device?.name;
  return h('div', {}, pageHead('Devices'),
    group('', [h('div', { class: 'status-card' }, icon('check', 18),
      h('div', { class: 'row-text' },
        h('div', { class: 'status-card-title' }, `You’re connected from ${what}`),
        h('div', { class: 'status-card-msg' }, `${here ? `It’s paired as “${here}”. ` : ''}Everything still runs on your PC. To add another device, open Settings → Connect iPhone on the PC.`)))]),
    pairedDevices());
}

function iphonePage(ctx) {
  if (isRemoteClient()) return devicesPage(ctx);
  const qr = h('div', { class: 'qr-tile is-loading', 'aria-label': 'Pairing QR code' });
  const code = h('div', { class: 'pair-code', 'aria-live': 'polite' }, '····-····');
  const expiry = h('div', { class: 'pair-expiry' });
  const regen = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, icon('refresh', 14), 'Generate new code');
  const remoteNote = h('div', {});
  const serverBox = h('div', {});
  let pc = null;
  let timer = null;
  const remoteOn = () => state.status?.remote?.state === 'on';
  const goRemote = (label) => {
    const b = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, label, icon('chevronRight', 14));
    b.addEventListener('click', () => ctx.show('remote'));
    return b;
  };

  // The iPhone can only reach this PC once remote access is on: say so instead of showing a QR code
  // and an address (127.0.0.1) that would never work on the phone.
  function renderReach() {
    remoteNote.replaceChildren(remoteOn() ? '' : h('div', { class: 'warn-card', role: 'note' }, icon('warning', 16),
      h('div', { style: { flex: '1', minWidth: '0' } }, h('div', {}, 'Remote access is off, so your iPhone can’t reach this PC yet. Turn it on first, then scan the code.'),
        h('div', { style: { marginTop: '12px' } }, goRemote('Turn on remote access')))));
    const url = pc?.serverUrl || state.status?.remote?.url || '';
    if (remoteOn() && url && reachableFromOtherDevices(url)) {
      const text = h('code', {}, url);
      serverBox.replaceChildren(h('div', { class: 'url-row' }, text, copyButton(() => url, 'Copy address')));
    } else {
      serverBox.replaceChildren(h('div', { class: 'url-row' }, h('span', { class: 'row-desc', style: { marginTop: '0', flex: '1' } }, 'Turn on Remote access first. The address appears here once it’s on.')));
    }
  }

  const tick = () => {
    if (!pc) return;
    const left = Math.max(0, Math.round((Date.parse(pc.expiresAt) - Date.now()) / 1000));
    if (left <= 0) {
      expiry.replaceChildren(icon('clock', 14), 'This code has expired.');
      code.style.opacity = '0.4';
      qr.style.opacity = '0.25';
      return;
    }
    expiry.replaceChildren(icon('clock', 14), `Expires in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`);
  };
  async function newCode() {
    regen.disabled = true;
    try {
      pc = await api.post('/api/devices/pair-code', {});
      code.textContent = pc.code;
      code.style.opacity = '';
      qr.classList.remove('is-loading');
      qr.style.opacity = '';
      qr.replaceChildren(pc.qr && pc.qr.startsWith('data:image/') ? h('img', { src: pc.qr, alt: `QR code for pairing code ${pc.code}` }) : h('span', {}));
      renderReach();
      tick();
    } catch (err) {
      expiry.replaceChildren(h('span', { style: { color: 'var(--danger)' } }, err.message));
    }
    regen.disabled = false;
  }
  regen.addEventListener('click', newCode);
  newCode();
  renderReach();
  timer = setInterval(tick, 1000);
  ctx.cleanup(() => clearInterval(timer));
  // When remote access comes on, the QR code needs the new address: make a fresh code.
  let wasOn = remoteOn();
  ctx.watch('status', () => {
    const on = remoteOn();
    if (on === wasOn) return;
    wasOn = on;
    if (on) newCode(); else renderReach();
  });

  const devices = pairedDevices();
  const createKey = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, 'Create an API key');
  createKey.addEventListener('click', () => openApiKeyDialog({ onCreated: () => devices.reload() }));

  const steps = [
    'Install Tailscale on this PC and on your iPhone, and sign in with the same account on both.',
    'Turn on remote access in Settings → Remote access.',
    'Scan this code with the iPhone camera.',
    'In Safari, tap Share → Add to Home Screen.',
  ];
  return h('div', {}, pageHead('Connect iPhone'),
    h('p', { class: 'page-intro' }, 'Use Oracle on your iPhone, at home or away. Everything still runs on this PC.'),
    remoteNote,
    h('div', { class: 'pair-card' }, qr, h('div', { class: 'pair-info' }, h('div', { class: 'pair-label' }, 'Pairing code'), code, expiry, regen)),
    h('section', { class: 'group', style: { marginTop: '24px' } }, h('div', { class: 'group-label' }, h('span', {}, 'How to connect')),
      h('div', { class: 'group-body' }, h('ol', { class: 'steps' }, steps.map((s, i) => h('li', {}, h('span', { class: 'step-num' }, String(i + 1)), h('span', {}, s)))))),
    group('Using the Oracle iPhone app?', [h('div', { class: 'row stack' }, h('div', { class: 'row-desc', style: { marginTop: '0' } }, 'Enter this server address in the app, then the pairing code above.'), serverBox)]),
    devices,
    group('Other apps', [row({ label: 'API keys', desc: 'For other apps on your network that speak the OpenAI API, like editors or scripts.', control: createKey, cls: 'api-keys-row' })]),
    group('Security', [row({ label: 'Require pairing on this PC too', desc: 'Normally this PC’s own browser is trusted automatically.', control: settingSwitch('requireLoginOnPC', 'Require pairing on this PC') })]));
}

// ---- Remote access --------------------------------------------------------------------------

function remotePage(ctx) {
  const remote = () => state.status?.remote || {};
  const statusBox = h('div', {});
  // Only the PC may turn remote access on or off: elsewhere the page shows the status alone.
  const pc = !isRemoteClient();
  let busy = false;
  const seg = !pc ? null : segmented([
    { value: 'off', label: 'Off' }, { value: 'tailscale', label: 'Tailscale (recommended)' }, { value: 'lan', label: 'Home Wi-Fi only' },
  ], remote().mode || state.settings?.remoteMode || 'off', async (mode) => {
    busy = true;
    renderStatus({ mode, state: mode === 'off' ? 'off' : 'starting', message: mode === 'off' ? '' : 'Setting things up…' });
    try {
      const rs = await api.post('/api/remote', { mode });
      busy = false;
      if (state.settings) set({ settings: { ...state.settings, remoteMode: mode } });
      renderStatus(rs);
    } catch (err) {
      busy = false;
      toast(err.message, { kind: 'error' });
      seg.setValue(remote().mode || 'off');
      renderStatus(remote());
    }
  }, { label: 'Remote access', block: true });

  function renderStatus(rs) {
    const [label, dot] = REMOTE_STATES[rs.state] || [rs.state || 'Off', ''];
    const kids = [h('div', { class: 'status-card-title' }, label)];
    if (rs.message) kids.push(h('div', { class: 'status-card-msg' }, rs.message));
    if (rs.actionUrl) kids.push(externalButton(rs.state === 'needs-install' ? 'Download Tailscale' : rs.state === 'needs-login' ? 'Sign in to Tailscale' : 'Open Tailscale settings', rs.actionUrl));
    const rows = [h('div', { class: 'status-card' }, h('span', { class: `dot ${dot}`.trim() }), h('div', { class: 'row-text' }, kids))];
    if (rs.url) {
      const code = h('code', {}, rs.url);
      rows.push(row({ label: 'Address for your other devices', desc: h('div', { class: 'url-row' }, code), control: copyButton(() => rs.url, 'Copy address') }));
    }
    statusBox.replaceChildren(group('Status', rows, { note: pc ? undefined : pcOnlyNote() }));
  }
  renderStatus(remote());
  ctx.watch('status', () => { if (!busy) { renderStatus(remote()); seg?.setValue(remote().mode || 'off'); } });

  return h('div', {}, pageHead('Remote access'),
    h('p', { class: 'page-intro' }, 'Reach Oracle from your iPhone or another computer. Tailscale is a free private network between your own devices: nothing is opened to the public internet.'),
    seg ? h('div', { style: { marginBottom: '24px' } }, seg) : null,
    statusBox);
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
  const box = h('div', {}, loadingPage('llama.cpp'));
  let info = null;
  let backend = 'auto';
  let lastKey = '';

  function render() {
    if (!info) return;
    // Installing or updating llama.cpp is PC-only: elsewhere the page shows what's installed.
    const pc = !isRemoteClient();
    const es = { ...(info.status || {}), ...(state.status?.engine || {}) };
    const installing = es.state === 'installing';
    const ready = es.state === 'ready';
    const options = [{ value: 'auto', label: `Recommended${info.backends?.[0] ? ` · ${(BACKEND_LABELS[info.backends[0]] || info.backends[0]).replace(/\s*\(.*\)$/, '')}` : ''}` },
      ...(info.backends || []).map((b) => ({ value: b, label: BACKEND_LABELS[b] || b }))];
    const install = h('button', { type: 'button', class: 'btn btn-primary btn-sm', disabled: installing }, installing ? 'Installing…' : ready ? (es.updateAvailable ? 'Update' : 'Reinstall') : 'Install');
    install.addEventListener('click', async () => {
      try {
        await api.post('/api/engine/install', { backend });
        toast(ready ? 'Updating llama.cpp…' : 'Installing llama.cpp…', { kind: 'info' });
      } catch (err) { toast(err.message, { kind: 'error' }); }
    });
    const versionLabel = ready ? `${es.version || 'Installed'}${es.backend ? ` · ${BACKEND_LABELS[es.backend] || es.backend}` : ''}` : es.state === 'missing' ? 'Not installed' : es.state === 'error' ? 'Problem' : 'Installing';
    const versionRow = row({
      label: h('div', { class: 'model-row-name' }, h('span', {}, versionLabel), es.updateAvailable ? h('span', { class: 'badge accent' }, `Update available: ${es.updateAvailable}`) : null),
      desc: es.state === 'error' ? h('span', { style: { color: 'var(--danger)' } }, es.message || 'llama.cpp has a problem.') : es.path ? h('div', { class: 'row-desc mono row-path', title: es.path }, es.path) : (info.latest ? `Latest version: ${info.latest}` : ''),
    });
    const installRow = !pc ? null : row({
      label: 'Install or update',
      desc: installing ? h('div', { style: { display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '6px' } }, h('div', { class: 'card-progress-text' }, h('span', {}, es.message || 'Installing…'), h('span', {}, pct(es.progress))), progressBar(es.progress, 'thick'))
        : 'Downloads the right llama.cpp build for this PC. Your models and chats are kept.',
      control: h('div', { style: { display: 'flex', gap: '8px' } }, selectControl(options, backend, (v) => { backend = v; }, 'Engine build'), install),
      cls: 'wrap-control',
    });
    const deviceRows = (info.devices || []).filter((l) => String(l).trim()).map((l) => {
      const d = describeDevice(l);
      return h('div', { class: 'row' }, h('span', { class: 'row-icon' }, icon('monitor', 16)), h('div', { class: 'row-text' }, h('div', { class: 'row-label' }, d.name), d.detail ? h('div', { class: 'row-desc' }, d.detail) : null));
    });
    const serverState = state.status?.server || {};
    const restart = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, icon('refresh', 14), 'Restart');
    restart.addEventListener('click', async () => {
      try { await api.post('/api/server/restart', {}); toast('Restarting llama.cpp…', { kind: 'info' }); } catch (err) { toast(err.message, { kind: 'error' }); }
    });
    const sLabel = { running: 'Running', starting: 'Starting…', restarting: 'Restarting…', stopped: 'Stopped', error: 'Stopped with a problem' }[serverState.state] || 'Unknown';
    const sDot = { running: 'ok', starting: 'warn pulse', restarting: 'warn pulse', error: 'err' }[serverState.state] || '';
    const parts = [pageHead('llama.cpp'),
      h('p', { class: 'page-intro' }, 'llama.cpp is the free, open-source engine that runs models on your PC. Oracle installs and updates it for you.')];
    if (info.vcRuntimeOk === false) {
      parts.push(h('div', { class: 'warn-card', role: 'alert' }, icon('warning', 16), pc
        ? h('div', {}, 'llama.cpp needs the Microsoft Visual C++ runtime, which isn’t installed on this PC. ',
          h('a', { class: 'link-btn', href: VC_REDIST_URL, target: '_blank', rel: 'noopener noreferrer' }, 'Download it from Microsoft'), ', run it, then restart Oracle.')
        : h('div', {}, 'llama.cpp needs the Microsoft Visual C++ runtime, which isn’t installed on the PC running Oracle. Install it on the PC, then restart Oracle.')));
    }
    parts.push(group('Engine', [versionRow, installRow, row({ label: 'Check for updates', desc: 'Look for a newer llama.cpp once a day.', control: settingSwitch('checkUpdates', 'Check for updates') })],
      { note: pc ? undefined : pcOnlyNote('You can install or update llama.cpp on the PC running Oracle.') }));
    parts.push(group('Server', [row({ label: h('div', { class: 'model-row-name' }, h('span', { class: `dot ${sDot}` }), h('span', {}, sLabel)), desc: serverState.message || 'The background program that runs the model.', control: restart })]));
    parts.push(group('Graphics devices', deviceRows.length ? deviceRows : [row({ label: 'No graphics card found', desc: 'Models will run on the processor, which is slower.' })]));
    if (pc) {
      parts.push(group('Classic Llama Chat', [row({ label: 'llama.cpp’s own chat page', desc: 'The original web page that comes with llama.cpp. Only on this PC.', control: externalButton('Open', 'http://127.0.0.1:8485/') })]));
    }
    box.replaceChildren(...parts);
  }
  async function load() {
    try {
      info = await api.get('/api/engine');
      render();
    } catch (err) {
      box.replaceChildren(pageHead('llama.cpp'), errorBox(err.message, load));
    }
  }
  load();
  ctx.watch('status', () => {
    const es = state.status?.engine || {};
    const sv = state.status?.server || {};
    const key = `${es.state}|${es.progress}|${es.message}|${sv.state}`;
    if (key === lastKey) return;
    const wasInstalling = lastKey.startsWith('installing');
    lastKey = key;
    if (wasInstalling && es.state !== 'installing') load();
    else render();
  });
  return box;
}

// ---- Logs -----------------------------------------------------------------------------------

function logsPage(ctx) {
  let source = 'server';
  const pre = h('pre', { class: 'logs-box scroll', tabindex: '0', 'aria-label': 'Log' }, 'Loading…');
  const seg = segmented([{ value: 'server', label: 'llama.cpp' }, { value: 'app', label: 'Oracle' }], source, (v) => { source = v; pre.textContent = 'Loading…'; load(true); }, { label: 'Log source' });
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
  ctx.cleanup(() => clearInterval(timer));
  return h('div', { class: 'logs-page' }, pageHead('Logs'), h('div', { class: 'logs-toolbar' }, seg, copy, live), pre);
}

// ---- About ----------------------------------------------------------------------------------

function aboutPage() {
  const v = state.status?.app?.version || '1.0.0';
  const es = state.status?.engine || {};
  return h('div', {}, pageHead('About'),
    h('div', { class: 'about' }, h('div', { class: 'about-brand' }, mark(36), h('span', { class: 'wordmark' }, 'Oracle')), h('div', { class: 'about-version' }, `Version ${v}`)),
    h('p', { class: 'page-intro' }, 'Private AI that runs on your own PC. Your chats stay on this computer.'),
    group('', [
      row({ label: 'Source code', desc: 'Oracle on GitHub', control: externalButton('Open', REPO_URL) }),
      row({ label: 'Documentation', desc: 'How Oracle works and how to set it up', control: externalButton('Open', DOCS_URL) }),
      row({ label: 'Engine', desc: es.version ? `llama.cpp ${es.version}` : 'llama.cpp', control: externalButton('Open', 'https://github.com/ggml-org/llama.cpp') }),
    ]));
}

const PAGES = { general: generalPage, models: modelsPage, iphone: iphonePage, remote: remotePage, engine: enginePage, logs: logsPage, about: aboutPage };

// ---------------------------------------------------------------------------------------------
// Dialog
// ---------------------------------------------------------------------------------------------

/**
 * Open (or switch) the settings dialog. tab: one of TABS ids or '' (phone: the list).
 * navigate(tab, sub) is called when the user moves inside settings; onClose when it closes.
 */
export function openSettings(tab, sub, { navigateTo, onClose }) {
  if (!dlg) {
    const done = h('button', { type: 'button', class: 'btn btn-ghost settings-done' }, 'Done');
    const nav = h('nav', { class: 'settings-nav', 'aria-label': 'Settings' },
      h('div', { class: 'settings-nav-head' }, h('h2', { id: 'settings-title' }, 'Settings'), done));
    const tabs = {};
    for (const t of TABS) {
      const b = h('button', { type: 'button', class: 'settings-tab', role: 'tab', 'aria-selected': 'false', 'data-tab': t.id }, icon(t.icon, 16), h('span', {}, tabLabel(t)), icon('chevronRight', 16, 'chev'));
      b.addEventListener('click', () => navigateTo(t.id, ''));
      tabs[t.id] = b;
      nav.appendChild(b);
    }
    nav.setAttribute('role', 'tablist');
    nav.setAttribute('aria-orientation', 'vertical');
    nav.addEventListener('keydown', (e) => {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      const list = Object.values(tabs);
      const i = list.indexOf(document.activeElement);
      if (i < 0) return;
      e.preventDefault();
      list[(i + (e.key === 'ArrowDown' ? 1 : -1) + list.length) % list.length].focus();
    });
    // Desktop: an X in each page's title row. Phone: "‹ Settings" (or "‹ Models") and "Done" in a bar.
    const closeBtn = iconButton('x', 'Close settings', { cls: 'settings-close', tip: 'Close', kbd: 'Esc' });
    const backLabel = h('span', {}, 'Settings');
    const back = h('button', { type: 'button', class: 'btn btn-ghost sheet-back' }, icon('chevronLeft', 18), backLabel);
    const pageDone = h('button', { type: 'button', class: 'btn btn-ghost settings-done' }, 'Done');
    const sheetHead = h('div', { class: 'settings-sheet-head' }, back, pageDone);
    const page = h('div', { class: 'settings-page scroll', role: 'tabpanel' });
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
      initialFocus: () => (isPhone() ? (dlg?.tab ? back : done) : tabs[dlg?.tab]) || closeBtn,
    });
    closeBtn.addEventListener('click', () => modal.close());
    done.addEventListener('click', () => modal.close());
    pageDone.addEventListener('click', () => modal.close());
    back.addEventListener('click', () => {
      // Inside a model's settings, "back" goes to the Models list; otherwise to the settings list.
      if (dlg?.tab === 'models' && dlg.sub.startsWith('model:')) navigateTo('models', '');
      else navigateTo('', '');
    });
    dlg = { modal, el, nav, tabs, page, back, backLabel, sheetHead, closeBtn, tab: null, sub: null, cleanups: [], cleanupPage() { this.cleanups.forEach((f) => f()); this.cleanups = []; } };
  }
  showPage(tab, sub, navigateTo);
}

function showPage(tab, sub, navigateTo) {
  const d = dlg;
  const phone = isPhone();
  if (!tab && !phone) tab = 'general';
  d.el.classList.toggle('show-page', !!tab);
  for (const [id, b] of Object.entries(d.tabs)) b.setAttribute('aria-selected', String(id === tab));
  if (d.tab === tab && d.sub === sub && d.page.firstChild) return;
  d.cleanupPage();
  d.tab = tab;
  d.sub = sub || '';
  if (!tab) { d.page.replaceChildren(); return; }
  d.backLabel.textContent = tab === 'models' && d.sub.startsWith('model:') ? 'Models' : 'Settings';
  const fn = PAGES[tab] || PAGES.general;
  const ctx = {
    show: (t, s) => navigateTo(t, s || ''),
    rerender: () => { if (dlg === d && d.tab === tab) { d.cleanupPage(); d.page.replaceChildren(...build()); } },
    watch: (keys, f) => d.cleanups.push(on(keys, f)),
    cleanup: (f) => d.cleanups.push(f),
    firstRender: true,
  };
  const build = () => {
    const content = fn(ctx, d.sub);
    ctx.firstRender = false;
    // The close button lives in the page's title row (centred on the title, sticky with it).
    const head = content.querySelector('.page-head');
    if (head) head.appendChild(d.closeBtn);
    return phone ? [d.sheetHead, content] : [content];
  };
  const scroll = d.page.scrollTop;
  const sameTab = d.page.dataset.tab === tab && !sub;
  d.page.dataset.tab = tab;
  d.page.replaceChildren(...build());
  d.page.scrollTop = sameTab ? scroll : 0;
  d.page.classList.toggle('is-scrolled', d.page.scrollTop > 2);
}
