// Oracle 3.5 (docs/dev/CLUSTER.md): the group of Settings → Machines that says how the machines
// share the work (oracle/dispatch.py) and the shared folder (oracle/sharedfolder.py). GET
// /api/shared gives both; the settings shareWork, sharedFolder and sharedFolderPath change them
// (on the machine itself only, like the other Machines settings).
import { api } from '../api.js';
import { h, icon, switchControl, keepFocus } from './dom.js';
import { toast } from './toasts.js';
import { SHARE_WORK, sharedLine } from './clusterstate.js';

const ST = Object.freeze({
  title: 'Share the work',
  work: 'When a machine is busy',
  folder: 'Shared folder',
  folderHelp: 'One “Oracle Shared” folder on each machine, kept in step with your home machine’s (the one whose chats the others show). On the home it is one of the model’s work folders, “Shared”, so a reply can read and change its files, asking first as usual.',
  place: 'Where it is on this machine',
  change: 'Change…',
  reset: 'Use the usual place',
  now: 'Copy now',
  note: 'Switch the shared folder on here and on your home machine. Hidden and temporary files, and files over 4 GB, stay where they are. A file changed on two machines at once is kept twice, never lost.',
  phone: 'This is switched on and off on the machine itself.',
});

/**
 * The group, as an element that keeps itself up to date. kit: {row, group, selectControl,
 * saveSettings} of ui/settings.js; pc: this page is on the machine itself.
 */
export function clusterGroup({ row, group, selectControl, saveSettings }, pc) {
  const box = h('div', {});
  let view = null;
  let shown = '';

  async function load() {
    try {
      view = await api.get('/api/shared');
    } catch {
      view = view || null;
    }
    const sig = JSON.stringify(view);
    if (sig === shown) return;
    shown = sig;
    keepFocus(box, draw);
  }

  async function change(patch) {
    try {
      await saveSettings(patch);
    } catch (err) {
      toast(err.message, { kind: 'error' });
    }
    load();
  }

  async function pickPlace() {
    const { openFolderPicker } = await import('./folderpicker.js');
    const picked = await openFolderPicker({ purpose: 'work', start: view?.path || '' });
    if (picked?.path) change({ sharedFolderPath: picked.path });
  }

  function draw() {
    if (!view || typeof view.on !== 'boolean') { box.replaceChildren(); return; }
    const rows = [];
    const mode = SHARE_WORK.find((x) => x.value === view.shareWork) || SHARE_WORK[1];
    rows.push(row({
      label: ST.work, desc: mode.help,
      control: pc ? selectControl(SHARE_WORK.map(({ value, label }) => ({ value, label })), mode.value, (v) => change({ shareWork: v }), ST.work)
        : h('span', { class: 'row-value' }, mode.label),
    }));
    rows.push(row({
      label: ST.folder, desc: ST.folderHelp,
      control: pc ? switchControl(view.on, (v, el) => saveSettings({ sharedFolder: v }).then(load).catch((err) => { toast(err.message, { kind: 'error' }); el.setAttribute('aria-checked', String(!v)); }), ST.folder)
        : h('span', { class: 'row-value' }, view.on ? 'On' : 'Off'),
    }));
    if (view.on) {
      const actions = h('div', { class: 'wf-row-actions' });
      if (pc) {
        const pick = h('button', { type: 'button', class: 'btn btn-secondary btn-sm', 'data-focus-key': 'shared-place' }, ST.change);
        pick.addEventListener('click', pickPlace);
        actions.append(pick);
        if (view.custom) {
          const reset = h('button', { type: 'button', class: 'btn btn-ghost btn-sm' }, ST.reset);
          reset.addEventListener('click', () => change({ sharedFolderPath: '' }));
          actions.append(reset);
        }
      }
      rows.push(row({
        label: h('div', { class: 'row-label wf-name' }, icon('folder', 16, 'wf-icon'), h('span', {}, ST.place)),
        desc: h('div', { class: 'row-desc' }, h('div', { class: 'mono wf-path', title: view.path }, view.path)),
        control: actions, cls: 'wf-row',
      }));
      const s = sharedLine(view);
      const state = h('div', { class: 'row-desc machine-state' }, h('span', { class: `dot ${s.dot}`.trim(), 'aria-hidden': 'true' }),
        h('span', {}, [s.text, s.detail].filter(Boolean).join('. ')));
      const control = h('div', { class: 'row-control' });
      if (view.role === 'copy') {
        const now = h('button', { type: 'button', class: 'btn btn-secondary btn-sm', 'data-focus-key': 'shared-now' }, ST.now);
        now.addEventListener('click', async () => {
          try {
            view = await api.post('/api/shared/sync', {});
          } catch (err) {
            toast(err.message, { kind: 'error' });
          }
          setTimeout(load, 1500);
        });
        control.append(now);
      }
      rows.push(h('div', { class: 'row', role: 'status' }, h('div', { class: 'row-text' }, state), control));
    }
    box.replaceChildren(group(ST.title, rows, { note: pc ? ST.note : ST.phone }));
  }

  load();
  return { el: box, refresh: load };
}
