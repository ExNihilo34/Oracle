// Folders Oracle may work in (Oracle 2.4): the list in Settings → Folders, the folder rows and
// pill of the "+" menu, the Folders box of a project page, and the answers to a folder step that
// asks (Allow / Allow all in this reply / Don't allow) and its Undo.
//
// Folders are added only on the PC itself (a folder dialog of the PC's own drives); only the PC
// may let Oracle change the files in one ("Read and edit"). Any device may switch a folder on in a
// chat, link it to a project, lower it to "Read only", rename it or remove it. The list comes from
// GET /api/workfolders and is loaded again whenever Status.workFolders.version changes.
//
// Everything here appears only when the PC lists "folders" in Status.features.
import { api } from '../api.js';
import { h, icon, switchControl, timeAgo } from './dom.js';
import { state, set, on, notify, navigate } from './store.js';
import { openModal, confirmDialog, promptDialog } from './overlay.js';
import { toast } from './toasts.js';
import { onPC } from './access.js';
import { addToolRow, addToolPill, toolRow } from './toolsmenu.js';
import { setStepActions } from './steps.js';
import { screenArmed } from './screenstate.js';
import { T as RT } from './reachstate.js';

export const T = Object.freeze({
  page: 'Folders',
  intro: 'Let Oracle work with files on this PC: read them, find things in them and, if you allow it, change them. Oracle only sees the folders you add here, and only in the chats and projects you switch them on in.',
  introPhone: 'Oracle can work with files in folders on your PC: read them, find things in them and, if you allow it, change them. The files stay on the PC.',
  add: 'Add a folder',
  addPhone: 'Folders are added on the PC itself, in Settings → Folders.',
  listNote: 'Oracle never sees files outside these folders. Removing a folder here leaves it and its files on the PC as they are.',
  none: 'No folders yet.',
  read: 'Read only',
  edit: 'Read and edit',
  readHelp: 'Oracle can look at the files but never change them.',
  editHelp: 'Oracle can also make, change, move and delete files. It asks you first.',
  editPcOnly: 'Only the PC itself can let Oracle change files.',
  askLabel: 'Ask before',
  askChanges: 'Every change',
  askDeletes: 'Only deleting',
  askHelp: 'Oracle always shows what it changed, and you can undo any change for 7 days.',
  missing: 'This folder can’t be found on the PC right now.',
  menuHeading: 'Folders',
  menuAdd: 'Add a folder…',
  menuNone: 'Let Oracle work with files on your PC.',
  fromProject: 'On for every chat in this project.',
  withScreen: 'Not while screen control is on in this chat.',
  projectHelp: 'Folders switched on here can be used in every chat and thread of this project.',
  projectNone: 'No folders. Choose folders on this PC that this project may use.',
  choose: 'Choose folders',
});

/** Does the PC have folder access (Status.features)? */
export function hasFolders() {
  const f = state.status?.features;
  return Array.isArray(f) && f.includes('folders');
}

const accessText = (f) => (f.access === 'edit' ? T.edit : T.read);
const isDraft = (chat) => !chat || !!chat._draft;
const ids = (v) => (Array.isArray(v) ? v.filter((x) => typeof x === 'string') : []);

// ---------------------------------------------------------------------------------------------
// The list
// ---------------------------------------------------------------------------------------------

let loadedVersion = null;
let loading = null;

/** Load the folders from the PC (state.workFolders). Resolves the list, or [] when it can't. */
export function loadWorkFolders({ force = false } = {}) {
  if (!hasFolders()) return Promise.resolve([]);
  const version = state.status?.workFolders?.version ?? null;
  if (!force && Array.isArray(state.workFolders) && version === loadedVersion) return Promise.resolve(state.workFolders);
  if (loading && !force) return loading;
  loading = (async () => {
    try {
      const list = await api.get('/api/workfolders');
      loadedVersion = version;
      set({ workFolders: Array.isArray(list) ? list.filter((f) => f && typeof f.id === 'string') : [] });
    } catch {
      if (!Array.isArray(state.workFolders)) set({ workFolders: [] });
    } finally {
      loading = null;
    }
    return state.workFolders;
  })();
  return loading;
}

const folders = () => (Array.isArray(state.workFolders) ? state.workFolders : []);

/** The folders a project links (its chats and threads have them). */
export function projectFolders(projectId) {
  if (!projectId) return [];
  return folders().filter((f) => ids(f.projects).includes(projectId));
}

/** The ids of the folders switched on in the open chat (or the chat about to be made) itself. */
export function chatFolderIds(chat = state.chat) {
  if (isDraft(chat)) return ids(state.draftTools?.folders);
  return ids(chat.folders);
}

/** The project of the open chat (or of the new chat being started on a project page). */
function chatProjectId(chat = state.chat) {
  if (!isDraft(chat)) return chat.projectId || '';
  return state.route?.name === 'project' ? state.route.id || '' : chat?.projectId || '';
}

/** What POST /api/chats gets for the folders chosen before the chat exists: {folders} or {}. */
export function newChatFolders() {
  const chosen = ids(state.draftTools?.folders);
  return hasFolders() && chosen.length ? { folders: chosen } : {};
}

/** Switch a folder on or off in the open chat (or the chat about to be made). */
export async function setChatFolder(folderId, next) {
  const chat = state.chat;
  const now = chatFolderIds(chat);
  const want = next ? [...new Set([...now, folderId])] : now.filter((x) => x !== folderId);
  if (isDraft(chat)) {
    set({ draftTools: { ...(state.draftTools || {}), folders: want } });
    return true;
  }
  const prev = chat.folders;
  chat.folders = want;
  notify('chat');
  try {
    const fresh = await api.patch(`/api/chats/${encodeURIComponent(chat.id)}`, { folders: want });
    if (state.chat === chat && fresh) {
      chat.folders = ids(fresh.folders);
      notify('chat');
    }
    return true;
  } catch (err) {
    if (state.chat === chat) {
      chat.folders = prev;
      notify('chat');
    }
    toast(err.message, { kind: 'error' });
    return false;
  }
}

// ---------------------------------------------------------------------------------------------
// The "+" menu and the pill
// ---------------------------------------------------------------------------------------------

function folderRows({ close }) {
  if (!hasFolders()) return null;
  loadWorkFolders();
  const list = folders();
  const rows = [h('div', { class: 'menu-sep', role: 'separator' }), h('div', { class: 'menu-heading', role: 'presentation' }, T.menuHeading)];
  if (!list.length) {
    const add = h('button', { type: 'button', class: 'menu-item tool-row', role: 'menuitem', 'data-focus-key': 'tool-folder-add' },
      icon('folder', 18), h('span', { class: 'tool-text' }, h('span', { class: 'tool-label' }, T.menuAdd), h('span', { class: 'tool-help' }, T.menuNone)));
    add.addEventListener('click', () => { close(); navigate('#/settings/folders'); });
    rows.push(add);
    return rows;
  }
  const mine = chatFolderIds();
  const fromProject = new Set(projectFolders(chatProjectId()).map((f) => f.id));
  const screen = screenArmed();
  for (const f of list) {
    const linked = fromProject.has(f.id);
    const blocked = screen ? { text: T.withScreen } : linked ? { text: T.fromProject } : f.exists === false ? { text: T.missing } : null;
    rows.push(...toolRow({
      id: `folder-${f.id}`, iconName: 'folder', label: f.name || 'Folder', help: accessText(f),
      checked: !screen && (linked || mine.includes(f.id)), blocked,
      onToggle: (next) => setChatFolder(f.id, next),
    }));
  }
  return rows;
}

function folderPill() {
  if (!hasFolders() || screenArmed()) return null;
  const byId = new Map(folders().map((f) => [f.id, f]));
  const mine = chatFolderIds().filter((id) => byId.has(id));
  const linked = projectFolders(chatProjectId()).map((f) => f.id);
  const on = [...new Set([...linked, ...mine])];
  if (!on.length) return null;
  const label = on.length === 1 ? byId.get(on[0])?.name || 'Folder' : `${on.length} folders`;
  const tip = `Oracle can use ${on.map((id) => byId.get(id)?.name).filter(Boolean).join(', ')}`;
  const turnOff = () => Promise.all(mine.map((id) => setChatFolder(id, false)));
  const nodes = [];
  if (mine.length) {
    const x = h('button', { type: 'button', class: 'tool-pill-x', 'aria-label': mine.length === 1 ? 'Turn off this folder' : 'Turn off these folders', 'data-tip': 'Turn off' }, icon('x', 16));
    x.addEventListener('click', turnOff);
    nodes.push(h('span', { class: 'tool-pill only-desktop', title: tip }, icon('folder', 16), h('span', { class: 'tool-pill-label' }, label), x));
    const round = h('button', { type: 'button', class: 'tool-pill is-icon only-phone', 'aria-label': `${tip}. Turn off`, 'data-tip': `${tip}. Turn off` }, icon('folder', 16));
    round.addEventListener('click', turnOff);
    nodes.push(round);
  } else {
    nodes.push(h('span', { class: 'tool-pill only-desktop', title: tip }, icon('folder', 16), h('span', { class: 'tool-pill-label' }, label)),
      h('span', { class: 'tool-pill is-icon only-phone', role: 'img', 'aria-label': tip, 'data-tip': tip }, icon('folder', 16)));
  }
  return { key: `folders:${on.join(',')}:${mine.join(',')}`, nodes };
}

// ---------------------------------------------------------------------------------------------
// Folder steps: answers and Undo
// ---------------------------------------------------------------------------------------------

function chatOfStep(step) {
  const chat = state.chat;
  if (!chat || chat._draft) return null;
  return (chat.messages || []).some((m) => Array.isArray(m?.steps) && m.steps.some((s) => s?.id === step.id)) ? chat : null;
}

async function answerStep(step, answer) {
  const chat = chatOfStep(step) || state.chat;
  if (!chat?.id) throw new Error('No chat');
  try {
    await api.post(`/api/chats/${encodeURIComponent(chat.id)}/steps/${encodeURIComponent(step.id)}/answer`,
      // (askId: the question's own name, so a late answer can't answer a later question)
      { answer, ...(typeof step.askId === 'string' && step.askId ? { askId: step.askId } : {}) });
  } catch (err) {
    toast(err.message, { kind: 'error' });
    throw err;
  }
}

async function undoStep(step) {
  const ok = await confirmDialog({
    title: 'Undo this change?',
    message: step.tool === 'delete_file' ? 'The file comes back where it was.'
      : step.tool === 'move_file' ? 'The file goes back where it was.'
        : 'The file goes back to how it was before this change.',
    confirm: 'Undo',
  });
  if (!ok) return;
  try {
    await api.post(`/api/workfolders/changes/${encodeURIComponent(step.change)}/undo`, {});
  } catch (err) {
    toast(err.message, { kind: 'error' });
    return;
  }
  // The PC marks the step as undone in the chat too; this page shows it at once.
  for (const m of state.chat?.messages || []) {
    for (const s of Array.isArray(m?.steps) ? m.steps : []) if (s?.change === step.change) s.undone = true;
  }
  notify('chat');
  toast('Undone.', { kind: 'success' });
}

// ---------------------------------------------------------------------------------------------
// Settings → Folders
// ---------------------------------------------------------------------------------------------

/** Add a folder (PC only): the folder dialog, then how much Oracle may do in it. */
async function addFolder() {
  const { openFolderPicker } = await import('./folderpicker.js');
  const picked = await openFolderPicker({ purpose: 'work' });
  if (!picked?.path) return;
  const access = await accessDialog(picked.path);
  if (!access) return;
  try {
    await api.post('/api/workfolders', { path: picked.path, access });
    await loadWorkFolders({ force: true });
    toast('Folder added. Switch it on in a chat with the + button.', { kind: 'success' });
  } catch (err) {
    toast(err.message, { kind: 'error' });
  }
}

/** How much Oracle may do in a new folder: resolves 'read', 'edit' or null. */
function accessDialog(path) {
  return new Promise((resolve) => {
    let result = null;
    let choice = 'read';
    const id = `wf-${Math.random().toString(36).slice(2, 8)}`;
    const option = (value, label, help) => {
      const b = h('button', { type: 'button', role: 'radio', class: 'wf-choice', 'aria-checked': String(value === choice) },
        h('span', { class: 'wf-radio', 'aria-hidden': 'true' }), h('span', { class: 'wf-choice-text' }, h('span', { class: 'wf-choice-label' }, label), h('span', { class: 'wf-choice-help' }, help)));
      b.dataset.value = value;
      b.addEventListener('click', () => {
        choice = value;
        for (const x of group.children) x.setAttribute('aria-checked', String(x.dataset.value === choice));
      });
      return b;
    };
    const group = h('div', { class: 'wf-choices', role: 'radiogroup', 'aria-label': 'What Oracle may do' },
      option('read', T.read, T.readHelp), option('edit', T.edit, T.editHelp));
    group.addEventListener('keydown', (e) => {
      if (!['ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight'].includes(e.key)) return;
      e.preventDefault();
      const all = [...group.children];
      const i = all.findIndex((x) => x.dataset.value === choice);
      const next = all[(i + (e.key === 'ArrowDown' || e.key === 'ArrowRight' ? 1 : all.length - 1)) % all.length];
      next.click();
      next.focus();
    });
    const cancel = h('button', { type: 'button', class: 'btn btn-secondary' }, 'Cancel');
    const ok = h('button', { type: 'button', class: 'btn btn-primary' }, 'Add folder');
    const el = h('div', { class: 'dialog', 'aria-labelledby': id },
      h('h2', { id }, 'What may Oracle do here?'),
      h('p', { class: 'mono wf-path' }, path),
      group,
      h('div', { class: 'dialog-actions' }, cancel, ok));
    const modal = openModal(el, { onClose: () => resolve(result), initialFocus: group.firstChild });
    cancel.addEventListener('click', () => modal.close());
    ok.addEventListener('click', () => { result = choice; modal.close(); });
  });
}

async function updateFolder(f, patch) {
  try {
    await api.patch(`/api/workfolders/${encodeURIComponent(f.id)}`, patch);
    await loadWorkFolders({ force: true });
    return true;
  } catch (err) {
    toast(err.message, { kind: 'error' });
    return false;
  }
}

async function removeFolder(f) {
  const ok = await confirmDialog({
    title: `Remove “${f.name}”?`,
    message: 'Oracle stops using this folder in every chat and project. The folder and its files stay on the PC as they are.',
    confirm: 'Remove', danger: true,
  });
  if (!ok) return;
  try {
    await api.del(`/api/workfolders/${encodeURIComponent(f.id)}`);
    await loadWorkFolders({ force: true });
  } catch (err) {
    toast(err.message, { kind: 'error' });
  }
}

async function renameFolder(f) {
  const name = await promptDialog({ title: 'Rename folder', label: 'Name', value: f.name || '', confirm: 'Rename', maxLength: 60 });
  if (typeof name !== 'string' || !name.trim() || name.trim() === f.name) return;
  await updateFolder(f, { name: name.trim() });
}

/**
 * Settings → Folders. helpers: the building blocks of ui/settings.js
 * ({row, group, pageHead, selectControl, saveSettings, pcOnlyNote}).
 */
export function foldersPage(ctx, { row, group, pageHead, selectControl, saveSettings }) {
  const pc = onPC(state.auth);
  const listBox = h('div', {});
  const addBtn = pc ? h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, icon('plus', 14), T.add) : null;
  addBtn?.addEventListener('click', addFolder);

  function folderRow(f) {
    const access = selectControl(
      pc || f.access === 'edit' ? [{ value: 'read', label: T.read }, { value: 'edit', label: T.edit }] : [{ value: 'read', label: T.read }],
      f.access, (v) => updateFolder(f, { access: v }).then((ok) => { if (!ok) access.setValue(f.access); }), `What Oracle may do in ${f.name}`);
    const more = h('div', { class: 'wf-row-actions' }, access);
    const rename = h('button', { type: 'button', class: 'btn btn-ghost btn-sm' }, 'Rename');
    rename.addEventListener('click', () => renameFolder(f));
    const remove = h('button', { type: 'button', class: 'btn btn-ghost btn-sm wf-remove' }, 'Remove');
    remove.addEventListener('click', () => removeFolder(f));
    more.append(rename, remove);
    const projects = ids(f.projects).map((id) => state.projects?.find((p) => p.id === id)?.name).filter(Boolean);
    const desc = h('div', { class: 'row-desc' },
      h('div', { class: 'mono wf-path', title: f.path }, f.path),
      f.exists === false ? h('div', { class: 'wf-missing' }, icon('alert', 14), T.missing) : null,
      projects.length ? h('div', {}, `Projects: ${projects.join(', ')}`) : null,
      f.addedAt ? h('div', { class: 'wf-added' }, `Added ${timeAgo(f.addedAt)}`) : null);
    return row({ label: h('div', { class: 'row-label wf-name' }, icon('folder', 16, 'wf-icon'), h('span', {}, f.name)), desc, control: more, cls: 'wf-row' });
  }

  /** A folder on another of the person's machines (Oracle 3.3): shown, never changed from here. */
  function remoteRow(f) {
    return row({
      label: h('div', { class: 'row-label wf-name' }, icon('folder', 16, 'wf-icon'), h('span', {}, f.name)),
      control: h('span', { class: 'row-value' }, accessText(f)), cls: 'wf-row',
    });
  }

  function draw() {
    const list = folders().filter((f) => !f.remote);
    const remote = folders().filter((f) => f.remote);
    const rows = list.length ? list.map(folderRow) : [row({ label: T.none, desc: pc ? T.intro : T.addPhone })];
    listBox.replaceChildren(group('Your folders', rows, { action: addBtn, note: pc ? T.listNote : T.addPhone }),
      ...(remote.length ? [group(RT.elsewhere, remote.map(remoteRow), { note: RT.elsewhereNote })] : []));
  }

  const ask = state.settings?.folderAsk === 'deletes' ? 'deletes' : 'changes';
  const askRow = row({
    label: T.askLabel,
    desc: T.askHelp,
    control: pc
      ? selectControl([{ value: 'changes', label: T.askChanges }, { value: 'deletes', label: T.askDeletes }], ask,
        (v) => saveSettings({ folderAsk: v }).catch(() => {}), T.askLabel)
      : h('span', { class: 'row-value' }, ask === 'deletes' ? T.askDeletes : T.askChanges),
  });

  draw();
  ctx.watch('workFolders projects', draw);
  ctx.watch('status', () => loadWorkFolders());
  loadWorkFolders({ force: true });
  return h('div', {}, pageHead(T.page),
    h('p', { class: 'page-intro' }, pc ? T.intro : T.introPhone),
    listBox,
    group('Asking first', [askRow], { note: pc ? null : T.editPcOnly }));
}

// ---------------------------------------------------------------------------------------------
// A project's folders
// ---------------------------------------------------------------------------------------------

/** The folders a project may use: a dialog with a switch for each folder. */
export async function openProjectFolders(p) {
  await loadWorkFolders();
  const id = `wfp-${Math.random().toString(36).slice(2, 8)}`;
  const list = h('div', { class: 'group-body' });
  let linked = new Set(projectFolders(p.id).map((f) => f.id));
  const draw = () => {
    // (A project's folders are on the machine that keeps it; folders on other machines are
    // switched on in a chat.)
    const all = folders().filter((f) => !f.remote);
    if (!all.length) {
      list.replaceChildren(h('p', { class: 'box-help' }, onPC(state.auth) ? 'No folders yet. Add one in Settings → Folders.' : T.addPhone));
      return;
    }
    list.replaceChildren(...all.map((f) => h('div', { class: 'row' },
      h('div', { class: 'row-text' }, h('div', { class: 'row-label wf-name' }, icon('folder', 16, 'wf-icon'), h('span', {}, f.name)), h('div', { class: 'row-desc' }, accessText(f))),
      h('div', { class: 'row-control' }, switchControl(linked.has(f.id), async (next, sw) => {
        const want = next ? [...linked, f.id] : [...linked].filter((x) => x !== f.id);
        try {
          await api.patch(`/api/projects/${encodeURIComponent(p.id)}`, { folders: want });
          linked = new Set(want);
          await loadWorkFolders({ force: true });
        } catch (err) {
          sw.setAttribute('aria-checked', String(!next));
          toast(err.message, { kind: 'error' });
        }
      }, `Use ${f.name} in this project`)))));
  };
  draw();
  const done = h('button', { type: 'button', class: 'btn btn-primary' }, 'Done');
  const settingsBtn = onPC(state.auth) ? h('button', { type: 'button', class: 'btn btn-secondary' }, 'Folder settings') : null;
  const el = h('div', { class: 'dialog wf-project-dialog', 'aria-labelledby': id },
    h('h2', { id }, 'Folders for this project'),
    h('p', {}, T.projectHelp),
    h('section', { class: 'group' }, list),
    h('div', { class: 'dialog-actions' }, settingsBtn, done));
  const modal = openModal(el, { initialFocus: done });
  done.addEventListener('click', () => modal.close());
  settingsBtn?.addEventListener('click', () => { modal.close(); navigate('#/settings/folders'); });
}

/** The Folders box of a project page (desktop side column), filled in place. */
export function fillProjectFoldersBox(box, p) {
  const on = !!p && hasFolders();
  box.hidden = !on;
  if (!on) return;
  loadWorkFolders();
  const linked = projectFolders(p.id);
  const btn = h('button', { type: 'button', class: 'btn btn-secondary btn-sm files-add' }, linked.length ? 'Change' : T.choose);
  btn.addEventListener('click', () => openProjectFolders(p));
  box.replaceChildren(h('div', { class: 'box-head' }, h('h2', {}, T.page), btn),
    linked.length
      ? h('ul', { class: 'wf-proj-list' }, linked.map((f) => h('li', {}, icon('folder', 14), h('span', {}, f.name), h('span', { class: 'wf-proj-access' }, accessText(f)))))
      : h('p', { class: 'box-help' }, T.projectNone));
}

/** The line of the project page's phone rows: "Folders · 2". */
export function projectFoldersLine(p) {
  const n = projectFolders(p.id).length;
  return n ? `${n} folder${n === 1 ? '' : 's'}` : 'None';
}

// ---------------------------------------------------------------------------------------------
// Start
// ---------------------------------------------------------------------------------------------

/** Wire folder access into the page (once, at start). */
export function initFolderUI() {
  addToolRow(folderRows);
  addToolPill(folderPill);
  setStepActions({ answer: answerStep, undo: undoStep });
  let version = state.status?.workFolders?.version;
  on('status', () => {
    const v = state.status?.workFolders?.version;
    if (v === version) return;
    version = v;
    if (Array.isArray(state.workFolders) || hasFolders()) loadWorkFolders();
  });
}
