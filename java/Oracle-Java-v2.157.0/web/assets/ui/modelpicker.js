// Model picker: popover above the composer's model button (a bottom sheet on phones).
import { api } from '../api.js';
import { h, icon, progressBar, pct, metaLine, fitInfo } from './dom.js';
import { state, set, on, navigate } from './store.js';
import { openPopover, closePopover, menuKeys } from './overlay.js';
import { toast } from './toasts.js';
import { onPC } from './access.js';
import { serverProblem, MODELS_HIDDEN_TEXT, machineOf } from './modelline.js';

const onMac = () => state.status?.app?.os === 'darwin';

let pendingSwitch = null; // model id the user just picked; a toast follows when it is ready
let listRevision = 0;

export async function refreshModels() {
  const revision = ++listRevision;
  try {
    const models = await api.get('/api/models');
    if (revision===listRevision && models && Array.isArray(models.models)) set({ models });
  } catch { /* keep the last list */ }
}

/** Choose (and load) a model. ``quiet``: no "Switched to" toast when it is ready (the message box's
 * "Load now" for the model that is chosen already: its line shows the loading instead). */
export async function selectModel(model, { quiet = false } = {}) {
  pendingSwitch = quiet ? null : model.id;
  // Optimistic: show loading at once in the button and the status line.
  const st = state.status;
  if (st) set({ status: { ...st, model: { id: model.id, name: model.name, state: 'loading', progress: 0, vision: !!model.vision } } });
  try {
    const res = await api.post('/api/models/select', { id: model.id });
    if (res?.notice) {
      // A reply is using the current model: the switch waits until it is finished.
      pendingSwitch = null;
      toast(res.notice, { kind: 'info' });
      const cur = state.status;
      if (cur && cur.model?.id === model.id && st) set({ status: { ...cur, model: st.model } });
    }
  } catch (err) {
    pendingSwitch = null;
    toast(err.message, { kind: 'error' });
  }
}

export function remoteSelected() {
  const cur=state.status?.model;
  const row=state.models?.models?.find(m=>m.id===cur?.id);
  return !!(machineOf(cur) || machineOf(row) || cur?.source==='machine' || (!row && cur?.id?.includes('@')));
}

export async function unloadModel() {
  if (remoteSelected()) return;
  try {
    const res = await api.post('/api/models/unload', {});
    if (res?.notice) toast(res.notice, { kind: 'info' });
    else toast('Model unloaded. Your GPU memory is free.', { kind: 'success' });
  } catch (err) {
    toast(err.message, { kind: 'error' });
  }
}

/** Reload the selected model: it starts afresh, with the machines paired since it loaded. */
export async function reloadModel() {
  if (remoteSelected()) return;
  try {
    const res = await api.post('/api/models/reload', {});
    if (res?.notice) toast(res.notice, { kind: 'info' });
    else toast('Reloading the model…', { kind: 'info' });
  } catch (err) {
    toast(err.message, { kind: 'error' });
  }
}

/** Watch status for the model the user picked and confirm with a toast. */
export function initModelWatch() {
  let last = '';
  on('status', () => {
    const m = state.status?.model || {};
    const key = `${m.id}|${m.state}`;
    if (key === last) return;
    const prevId = last.split('|')[0];
    last = key;
    refreshSoon();
    if (!pendingSwitch || m.id !== pendingSwitch) {
      if (pendingSwitch && m.id && m.id !== pendingSwitch && prevId === pendingSwitch) pendingSwitch = null;
      return;
    }
    if (m.state === 'loaded') {
      toast(`Switched to ${m.name}`, { kind: 'success' });
      pendingSwitch = null;
    } else if (m.state === 'failed') {
      toast(m.message || `${m.name} couldn't load. Try a smaller model.`, { kind: 'error', duration: 7000 });
      pendingSwitch = null;
    }
  });
}

let refreshTimer = null;
function refreshSoon() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refreshModels, 150);
}

/** Installed models in a stable, alphabetical order (the current one doesn't jump to the top). */
export function sortedModels(models) {
  return [...(models || [])].sort((a, b) => String(a.name || a.id).localeCompare(String(b.name || b.id), undefined, { numeric: true, sensitivity: 'base' }));
}

export { machineOf };

/** A model's name without " · Mac mini" (for lists that already say which machine it is on). */
export function shortName(m) {
  const mc = machineOf(m);
  const name = String(m?.name || m?.id || '');
  const tail = mc ? ` · ${mc.name}` : '';
  return tail && name.endsWith(tail) ? name.slice(0, -tail.length) : name;
}

/**
 * Models grouped by where they run: [{machine: null, models}] first (this machine's), then one
 * group per other machine, each in sortedModels order. Machines are in name order.
 */
export function modelsByMachine(models) {
  const own = [];
  const others = new Map(); // machine id -> {machine, models}
  for (const m of sortedModels(models)) {
    const mc = machineOf(m);
    if (!mc) { own.push(m); continue; }
    if (!others.has(mc.id)) others.set(mc.id, { machine: mc, models: [] });
    others.get(mc.id).models.push(m);
  }
  const rest = [...others.values()].sort((a, b) => String(a.machine.name).localeCompare(String(b.machine.name), undefined, { sensitivity: 'base' }));
  return [{ machine: null, models: own }, ...rest];
}

/** Why a model can't be picked, or '' when it can. */
function blockedReason(m) {
  const f = fitInfo(m);
  if (!f.blocked) return '';
  if (m.usable === false) return m.problem || 'Oracle can’t load this model.';
  return 'This model needs more memory than this PC has.';
}

export function openModelPicker(anchor, { placement = 'top-end' } = {}) {
  const content = h('div', { class: 'model-picker' });
  const list = h('div', { class: 'mp-list', role: 'menu', 'aria-label': 'Models' });
  const getMore = h('button', { type: 'button', class: 'menu-item', role: 'menuitem' }, icon('folder', 16), h('span', { class: 'menu-label' }, 'Manage models…'));
  const unload = h('button', { type: 'button', class: 'menu-item', role: 'menuitem' }, icon('eject', 16), h('span', { class: 'menu-label' }, 'Unload model (free GPU memory)'));
  const reload = h('button', { type: 'button', class: 'menu-item', role: 'menuitem' }, icon('refresh', 16), h('span', { class: 'menu-label' }, 'Reload model'));
  content.append(list, h('div', { class: 'mp-foot', role: 'group' }, getMore, reload, unload));
  reload.addEventListener('click', () => { closePopover(); reloadModel(); });
  getMore.addEventListener('click', () => { closePopover(); navigate('#/settings/models'); });
  unload.addEventListener('click', () => { closePopover(); unloadModel(); });
  content.addEventListener('keydown', (e) => menuKeys(e, content));

  let focusedOnce = false;
  function render() {
    const focusedId = document.activeElement?.dataset?.modelId;
    const cur = state.status?.model || {};
    const models = state.models?.models;
    list.replaceChildren();
    if (!models) {
      for (let i = 0; i < 3; i++) list.appendChild(h('div', { class: 'mp-row is-skeleton', 'aria-hidden': 'true' }, h('div', { class: 'mp-text' }, h('div', { class: 'skeleton-line', style: { width: `${60 - i * 10}%` } }), h('div', { class: 'skeleton-line', style: { width: '40%', marginTop: '8px', height: '8px' } }))));
    } else if (!models.length && serverProblem(state.status)) {
      // (Its downloads and the other machines' models are listed by llama.cpp: they aren't gone.)
      const why = h('button', { type: 'button', class: 'link-btn' }, 'See why');
      why.addEventListener('click', () => { closePopover(); navigate('#/settings/engine'); });
      list.appendChild(h('div', { class: 'mp-empty' }, MODELS_HIDDEN_TEXT, ' ', why));
    } else if (!models.length) {
      list.appendChild(h('div', { class: 'mp-empty' }, 'No models on this PC yet.', h('br'),
        'Add a folder of GGUF models in Settings → Models.'));
    } else {
      const groups = modelsByMachine(models);
      // Headings only once another machine's models are in the list (Settings → Machines).
      const headed = groups.length > 1;
      for (const g of groups) {
        if (headed && g.models.length) list.appendChild(h('div', { class: 'menu-heading mp-heading', role: 'presentation' }, g.machine ? g.machine.name : `This ${onMac() ? 'Mac' : 'PC'}`));
        for (const m of g.models) {
          const isCurrent = m.id === cur.id;
          const loading = isCurrent ? cur.state === 'loading' : m.state === 'loading';
          const progress = isCurrent ? cur.progress : m.progress;
          const failed = isCurrent && cur.state === 'failed';
          const blocked = blockedReason(m);
          // Unavailable models stay in the list (and reachable by keyboard) with the reason as a tooltip.
          const row = h('button', {
            type: 'button', class: `mp-row${isCurrent ? ' is-current' : ''}`, role: 'menuitemradio', 'aria-checked': String(isCurrent),
            'aria-disabled': blocked ? 'true' : undefined, 'data-tip': blocked || undefined,
            'aria-description': blocked || undefined, 'data-model-id': m.id, 'data-menu-item': '',
          },
          h('div', { class: 'mp-text' },
            h('div', { class: 'mp-name' }, headed ? shortName(m) : m.name),
            metaLine(m, { cls: 'mp-detail', tools: true }),
            loading ? h('div', { class: 'mp-progress' }, progressBar(progress, 'warning', `Loading ${m.name}`), h('span', { class: 'tnum' }, `Loading · ${pct(progress)}`)) : null,
            failed ? h('div', { class: 'mp-failed' }, `Couldn't load. It may need more memory than ${machineOf(m) ? machineOf(m).name : `your ${onMac() ? 'Mac' : 'PC'}`} has free.`) : null),
          isCurrent && !loading && !failed ? icon('check', 16, 'menu-check') : null);
          row.addEventListener('click', () => {
            if (blocked) return;
            closePopover();
            if (!isCurrent || failed || cur.state === 'unloaded') selectModel(m);
          });
          list.appendChild(row);
        }
      }
    }
    unload.disabled = remoteSelected() || !(cur.id && (cur.state === 'loaded' || cur.state === 'loading' || cur.state === 'sleeping'));
    reload.disabled = remoteSelected() || !(cur.id && (cur.state === 'loaded' || cur.state === 'sleeping' || cur.state === 'failed'));
    if (focusedId) list.querySelector(`[data-model-id="${CSS.escape(focusedId)}"]`)?.focus({ preventScroll: true });
    else if (!focusedOnce && models) {
      focusedOnce = true;
      (list.querySelector('.mp-row.is-current:not([aria-disabled])') || list.querySelector('.mp-row:not([aria-disabled])'))?.focus({ preventScroll: true });
    }
    pop?.reposition();
  }

  const off = on('models status', render);
  let pop = null;
  pop = openPopover(anchor, content, { placement, width: 340, title: 'Models', label: 'Choose a model', onClose: off, className: 'mp-pop' });
  render();
  refreshModels();
  return pop;
}
