// Working on your other machines (Oracle 3.3, oracle/reach.py): the "Screen of <machine>" rows
// and pill of the "+" menu, and the group of Settings → Machines where a machine says what its
// other machines may use of it (its folders, its screen).
//
// The rows belong to the chat that is open (POST /api/chats/{id}/screen-machine {"machine": id}).
// Any device may switch them: the machine whose screen it is decides, in its own settings,
// whether it may be used, and every action is asked about in the chat.
import { api } from '../api.js';
import { h, icon, switchControl, keepFocus } from './dom.js';
import { state, notify, on } from './store.js';
import { confirmDialog } from './overlay.js';
import { toast } from './toasts.js';
import { addToolRow, addToolPill, toolRow, toolInfo } from './toolsmenu.js';
import { screenArmed, screenAnywhere } from './screenstate.js';
import { T, hasReach, reachMachines, commandMachines, noCommands, remoteScreen, screenBlocked } from './reachstate.js';

/** Switch the open chat on for that machine's screen ('' switches it off). */
export async function setRemoteScreen(machineId) {
  const chat = state.chat;
  if (!chat || chat._draft) return false;
  try {
    await api.post(`/api/chats/${encodeURIComponent(chat.id)}/screen-machine`, { machine: machineId });
    const reach = state.status?.reach;
    if (reach && typeof reach === 'object') {
      // (The next status says so too; until it comes, the row and the pill don't flicker.)
      const screens = { ...(reach.screens || {}) };
      if (machineId) screens[chat.id] = machineId;
      else delete screens[chat.id];
      reach.screens = screens;
      notify('status');
    }
    return true;
  } catch (err) {
    toast(err.message, { kind: 'error' });
    return false;
  }
}

function screenRows() {
  if (!hasReach()) return null;
  const machines = reachMachines().filter((m) => m.screen || m.shares);
  const runs = commandMachines();
  const why = runs.length ? '' : noCommands();
  if (!machines.length && !runs.length && !why) return null;
  const chat = state.chat;
  const draft = !chat || !!chat._draft;
  const mine = remoteScreen(chat);
  const rows = [h('div', { class: 'menu-sep', role: 'separator' })];
  if (machines.length || runs.length) rows.push(h('div', { class: 'menu-heading', role: 'presentation' }, T.heading));
  for (const m of machines) {
    const on_ = mine?.id === m.id;
    if (screenAnywhere() && !on_) {
      rows.push(...toolInfo({ id: `rscreen-${m.id}`, iconName: 'monitor', label: T.row(m.name), help: T.just(m.name), blocked: screenBlocked(m) }));
      continue;
    }
    const blocked = on_ ? null : screenBlocked(m, { draft, localScreen: screenArmed() });
    rows.push(...toolRow({
      id: `rscreen-${m.id}`, iconName: 'monitor', label: T.row(m.name), help: T.help, checked: on_, blocked,
      onToggle: (next) => setRemoteScreen(next ? m.id : ''),
    }));
  }
  if (why) rows.push(...toolInfo({ id: 'rcommands', iconName: 'terminal', label: T.noCommands, blocked: { text: `${why}.` } }));
  for (const m of runs) {
    rows.push(...toolInfo({ id: `rcommands-${m.id}`, iconName: 'terminal', label: T.commands(m.name), help: T.commandsHelp(m.name), blocked: m.away ? { text: T.commandsAway(m.name) } : null }));
  }
  return rows;
}

function screenPill() {
  const mine = remoteScreen();
  if (!mine) return null;
  const off = () => setRemoteScreen('');
  const label = T.pill(mine.name);
  const x = h('button', { type: 'button', class: 'tool-pill-x', 'aria-label': `Turn off ${label}`, 'data-tip': 'Turn off' }, icon('x', 16));
  x.addEventListener('click', off);
  const round = h('button', { type: 'button', class: 'tool-pill is-icon only-phone', 'aria-label': `${label}. Turn off`, 'data-tip': `${label}. Turn off` }, icon('monitor', 16));
  round.addEventListener('click', off);
  return { key: `rscreen:${mine.id}`, nodes: [h('span', { class: 'tool-pill only-desktop' }, icon('monitor', 16), h('span', { class: 'tool-pill-label' }, label), x), round] };
}

// ---------------------------------------------------------------------------------------------
// Settings → Machines: what this machine lets its other machines use
// ---------------------------------------------------------------------------------------------

const ST = Object.freeze({
  title: 'Let my other machines work on this one',
  note: 'For chats that run on another of your machines. Only machines you paired with a code can, and only while “Let my other machines use this one” is on. Nothing here is on until you switch it on.',
  folders: 'Work in these folders',
  foldersHelp: 'A chat on another of your machines can read the files in the folders below and, where you allow it, change them. The permissions of that chat decide whether it asks before it changes or deletes a file. Every change can be undone for 7 days.',
  screen: 'Use this screen',
  screenHelp: 'A chat on another of your machines can use the mouse and keyboard here. The permissions of that chat decide whether it asks before an action. A bar on this screen shows what is happening, and Esc stops it.',
  commands: 'Run commands here',
  commandsHelp: 'A chat on the machines you choose can run terminal commands here and start programs that keep running. The permissions of that chat decide whether it asks before a command. Trading, money and what is on either machine’s “Always ask about” list are always asked about. Switching a machine off stops what it is running here.',
  commandsFor: (name) => `Chats on ${name}`,
  commandsNone: 'No machine may run commands here yet. Switch on the ones that may.',
  commandsNoMachine: 'No other machine is paired with this one yet.',
  commandsOff: 'Also switch on “Run programs and commands” under Settings → Tools on this machine.',
  none: 'No folders yet. Add the folders your other machines may use.',
  add: 'Add a folder',
  read: 'Read only', edit: 'Read and edit',
  needsLend: 'Switch on “Let my other machines use this one” above first.',
  screenOff: 'Screen control is off on this machine. Switch it on, then press “Check this machine”.',
  unchecked: 'Press “Check this machine” once, so Oracle knows it can see and click here.',
  check: 'Check this machine',
  turnOn: 'Turn on screen control',
  usedBy: (names) => `${names.join(', ')} ${names.length === 1 ? 'is' : 'are'} using this screen now.`,
  phone: 'This is switched on and off on the machine itself.',
});

/**
 * The group, as an element that keeps itself up to date. kit: {row, group, selectControl,
 * saveSettings} of ui/settings.js; pc: this page is on the machine itself.
 */
export function shareGroup({ row, group, selectControl, saveSettings }, pc) {
  const box = h('div', {});
  let view = null;
  let shown = '';

  async function load() {
    try {
      view = await api.get('/api/reach');
    } catch {
      view = view || null;
    }
    const sig = JSON.stringify(view);
    if (sig === shown) return;
    shown = sig;
    keepFocus(box, draw);
  }

  async function addFolder() {
    const { openFolderPicker } = await import('./folderpicker.js');
    const picked = await openFolderPicker({ purpose: 'work' });
    if (!picked?.path) return;
    const edit = await confirmDialog({
      title: 'May Oracle change files here?',
      message: `${picked.path}\n\n“Read only”: Oracle can look at the files but never change them. “Read and edit”: it can also make, change, move and delete files. Permissions decide whether it asks first.`,
      confirm: ST.edit, cancel: ST.read,
    });
    try {
      await api.post('/api/reach/folders', { path: picked.path, access: edit ? 'edit' : 'read' });
    } catch (err) {
      toast(err.message, { kind: 'error' });
    }
    load();
  }

  function folderRow(f) {
    const control = h('div', { class: 'wf-row-actions' });
    if (pc) {
      const access = selectControl([{ value: 'read', label: ST.read }, { value: 'edit', label: ST.edit }], f.access, async (v) => {
        try {
          await api.patch(`/api/reach/folders/${encodeURIComponent(f.id)}`, { access: v });
        } catch (err) {
          toast(err.message, { kind: 'error' });
        }
        load();
      }, `What Oracle may do in ${f.name}`);
      const remove = h('button', { type: 'button', class: 'btn btn-ghost btn-sm wf-remove' }, 'Remove');
      remove.addEventListener('click', async () => {
        const ok = await confirmDialog({ title: `Remove “${f.name}”?`, message: 'Oracle stops using this folder everywhere. The folder and its files stay as they are.', confirm: 'Remove', danger: true });
        if (!ok) return;
        try {
          await api.del(`/api/reach/folders/${encodeURIComponent(f.id)}`);
        } catch (err) {
          toast(err.message, { kind: 'error' });
        }
        load();
      });
      control.append(access, remove);
    } else {
      control.append(h('span', { class: 'row-value' }, f.access === 'edit' ? ST.edit : ST.read));
    }
    return row({
      label: h('div', { class: 'row-label wf-name' }, icon('folder', 16, 'wf-icon'), h('span', {}, f.name)),
      desc: h('div', { class: 'row-desc' }, h('div', { class: 'mono wf-path', title: f.path }, f.path)), control, cls: 'wf-row',
    });
  }

  function draw() {
    if (!view) { box.replaceChildren(); return; }
    const rows = [];
    const save = (key) => (v, el) => saveSettings({ [key]: v }).then(load).catch(() => el.setAttribute('aria-checked', String(!v)));
    const value = (onNow) => h('span', { class: 'row-value' }, onNow ? 'On' : 'Off');
    if (pc && !view.lending) rows.push(h('div', { class: 'warn-card', role: 'note' }, icon('warning', 16), h('div', {}, ST.needsLend)));
    rows.push(row({ label: ST.folders, desc: ST.foldersHelp, control: pc ? switchControl(!!view.shareFolders, save('shareFolders'), ST.folders) : value(view.shareFolders) }));
    const list = Array.isArray(view.folders) ? view.folders : [];
    if (view.shareFolders || list.length) {
      rows.push(...(list.length ? list.map(folderRow) : [row({ label: ST.none })]));
      if (pc) {
        const add = h('button', { type: 'button', class: 'btn btn-secondary btn-sm', 'data-focus-key': 'reach-add-folder' }, icon('plus', 14), ST.add);
        add.addEventListener('click', addFolder);
        rows.push(h('div', { class: 'row' }, h('div', { class: 'row-text' }), h('div', { class: 'row-control' }, add)));
      }
    }
    if ('shareCommands' in view) {
      rows.push(row({ label: ST.commands, desc: ST.commandsHelp, control: pc ? switchControl(!!view.shareCommands, save('shareCommands'), ST.commands) : value(view.shareCommands) }));
      const mine = Array.isArray(view.commandMachines) ? view.commandMachines : [];
      if (view.shareCommands) {
        for (const m of mine) {
          const pick = (v, el) => saveSettings({ shareCommandsWith: mine.filter((x) => (x.id === m.id ? v : x.on)).map((x) => x.key) })
            .then(load).catch(() => el.setAttribute('aria-checked', String(!v)));
          rows.push(row({ label: ST.commandsFor(m.name), control: pc ? switchControl(!!m.on, pick, ST.commandsFor(m.name)) : value(m.on) }));
        }
        if (!mine.some((m) => m.on)) rows.push(h('div', { class: 'row' }, h('div', { class: 'row-text' }, h('div', { class: 'row-desc' }, mine.length ? ST.commandsNone : ST.commandsNoMachine))));
      }
      if (view.shareCommands && !view.codeRun) rows.push(h('div', { class: 'row' }, h('div', { class: 'row-text' }, h('div', { class: 'row-desc' }, ST.commandsOff))));
    }
    const screen = view.screen || {};
    if (screen.has) {
      rows.push(row({ label: ST.screen, desc: ST.screenHelp, control: pc ? switchControl(!!view.shareScreen, save('shareScreen'), ST.screen) : value(view.shareScreen) }));
      if (view.shareScreen && pc && (!screen.enabled || !screen.checked)) {
        const btn = h('button', { type: 'button', class: 'btn btn-secondary btn-sm', 'data-focus-key': 'reach-screen-fix' }, screen.enabled ? ST.check : ST.turnOn);
        btn.addEventListener('click', async () => {
          btn.setAttribute('aria-disabled', 'true');
          try {
            if (!screen.enabled) await saveSettings({ screenControl: true });
            else {
              const got = await api.post('/api/screen/check', {});
              if (got?.message) toast(got.message, { kind: got.ok === false ? 'error' : 'success' });
            }
          } catch (err) {
            toast(err.message, { kind: 'error' });
          }
          load();
        });
        rows.push(h('div', { class: 'row' }, h('div', { class: 'row-text' }, h('div', { class: 'row-desc' }, screen.enabled ? ST.unchecked : ST.screenOff)), h('div', { class: 'row-control' }, btn)));
      } else if (view.shareScreen && screen.available) {
        rows.push(h('div', { class: 'row' }, h('div', { class: 'row-text' }, h('div', { class: 'row-desc' }, `Can’t be used right now: ${screen.available}.`))));
      }
      const users = Array.isArray(view.usedBy) ? view.usedBy : [];
      if (users.length) rows.push(h('div', { class: 'row', role: 'status' }, h('div', { class: 'row-text' }, h('div', { class: 'row-desc machine-state' }, h('span', { class: 'dot ok', 'aria-hidden': 'true' }), h('span', {}, ST.usedBy(users))))));
    }
    box.replaceChildren(group(ST.title, rows, { note: pc ? ST.note : ST.phone }));
  }

  load();
  return { el: box, refresh: load };
}

/** Wire it into the page (once, at start). */
export function initReachUI() {
  addToolRow(screenRows);
  addToolPill(screenPill);
  on('status', () => {}); // (the menu and the pills follow the status themselves)
}
