// Permissions (Oracle 3.7, three choices since 3.8): who answers when a reply asks before it does
// something. "Ask": the person, every time. "Auto": Oracle goes ahead and asks only about the actions
// with the highest risk (oracle/risks.py names them). "Bypass": Oracle goes ahead with everything,
// except trading and money and what is on the person's own list ("Always ask about").
//
// The mode belongs to the machine that keeps the chats, so every device shows the same one: it is
// read from Status.approvals and set with PUT /api/approvals. A row in the "+" menu opens the
// choices, a pill shows that something goes ahead unasked. An Oracle without it (no "approvals" in
// Status.features) shows neither; one from before 3.8 has no "bypass" there, and offers two choices.
import { api } from '../api.js';
import { h, icon } from './dom.js';
import { state, notify } from './store.js';
import { openModal } from './overlay.js';
import { toast } from './toasts.js';
import { addToolRow, addToolPill } from './toolsmenu.js';

// (The iPhone app and the Windows app have the same words.)
export const T = Object.freeze({
  title: 'Permissions',
  row: 'Permissions',
  names: Object.freeze({ ask: 'Ask', auto: 'Auto', bypass: 'Bypass' }),
  help: Object.freeze({
    ask: 'Oracle asks before every change, program and command.',
    auto: 'Asks only about the riskiest actions.',
    bypass: 'Never asks, except about money and your list.',
  }),
  short: Object.freeze({ ask: 'Asks every time', auto: 'Asks about the riskiest only', bypass: 'Asks about money and your list' }),
  note: Object.freeze({
    auto: 'Oracle goes ahead by itself. It asks only before it deletes for good, sends something out, touches passwords, '
      + 'changes the computer, stops a program, or does anything that looks like trading or money. It goes by rules and can misjudge an action. '
      + 'Changes in shared folders can be undone for 7 days. This applies to all your devices.',
    bypass: 'Oracle does everything without asking. It can delete files for good, send emails and change the computer, '
      + 'and a web page or an email can mislead it into that. It still asks about trading and money, programs it can\'t look into, and your '
      + '“Always ask about” list. This applies to all your devices until you turn it off.',
  }),
  confirm: Object.freeze({ ask: 'Save', auto: 'Turn on Auto', bypass: 'Bypass permissions' }),
  list: 'Always ask about',
  listHelp: 'Programs, folders or words, with commas between. Holds in every mode.',
  listExample: 'For example: Broker bot, D:\\Ledger',
  on: (name) => `${name} is on. Turn off`,
  off: (name) => `Turn off ${name}`,
  allowed: 'Went ahead without asking',
  asking: (why) => `Oracle is asking because ${why}.`,
});

const LIST_MAX = 1000; // (oracle/config.py, clean_always_ask)

export function hasApprovals(status = state.status) {
  return Array.isArray(status?.features) && status.features.includes('approvals');
}

/** "ask", "auto" or "bypass", as the PC says it. Anything this page doesn't know counts as "ask". */
export function approvalMode(status = state.status) {
  const got = hasApprovals(status) ? status.approvals : null;
  if (got?.bypass === true) return 'bypass';
  return got?.mode === 'auto' ? 'auto' : 'ask';
}

/** Does this PC's Oracle have the third choice and the list (3.8)? */
export function hasBypass(status = state.status) {
  return hasApprovals(status) && typeof status.approvals?.bypass === 'boolean';
}

/** Set the mode and/or the list: {mode, alwaysAsk}. Resolves true when the PC took it. */
export async function setApprovals(change) {
  try {
    const got = await api.put('/api/approvals', change);
    // (The PC's next status says so too; until it comes, the row and the pill don't flicker.)
    if (state.status && got && typeof got === 'object') state.status.approvals = got;
    notify('status');
    return true;
  } catch (err) {
    toast(err.message, { kind: 'error' });
    return false;
  }
}

/** The choices, what the chosen one means, and the person's own list. Nothing changes before the button. */
export function openPermissions() {
  const was = approvalMode();
  const more = hasBypass();
  const list = more ? state.status.approvals.alwaysAsk || '' : '';
  let choice = was;
  const id = `perm-${Math.random().toString(36).slice(2, 8)}`;
  const option = (value) => {
    const b = h('button', { type: 'button', role: 'radio', class: 'wf-choice' },
      h('span', { class: 'wf-radio', 'aria-hidden': 'true' }),
      h('span', { class: 'wf-choice-text' }, h('span', { class: 'wf-choice-label' }, T.names[value]), h('span', { class: 'wf-choice-help' }, T.help[value])));
    b.dataset.value = value;
    b.addEventListener('click', () => { choice = value; render(); });
    return b;
  };
  const group = h('div', { class: 'wf-choices', role: 'radiogroup', 'aria-label': T.title }, ...(more ? ['ask', 'auto', 'bypass'] : ['ask', 'auto']).map(option));
  group.addEventListener('keydown', (e) => {
    const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const all = [...group.children];
    const next = all[(all.findIndex((x) => x.dataset.value === choice) + step + all.length) % all.length];
    next.click();
    next.focus();
  });
  const note = h('p', { class: 'perm-note', 'aria-live': 'polite' });
  const input = h('input', { class: 'input', type: 'text', value: list, placeholder: T.listExample, maxlength: String(LIST_MAX), autocomplete: 'off', 'aria-describedby': `${id}-list` });
  const cancel = h('button', { type: 'button', class: 'btn btn-secondary' }, 'Cancel');
  const ok = h('button', { type: 'submit', class: 'btn' });
  const el = h('form', { class: 'dialog perm-dialog', 'aria-labelledby': id },
    h('h2', { id }, T.title), group, note,
    more ? h('label', { class: 'field' }, h('span', { class: 'field-label' }, T.list), input, h('span', { class: 'perm-list-help', id: `${id}-list` }, T.listHelp)) : null,
    h('div', { class: 'dialog-actions' }, cancel, ok));

  function render() {
    for (const x of group.children) {
      const on = x.dataset.value === choice;
      x.setAttribute('aria-checked', String(on));
      x.tabIndex = on ? 0 : -1;
    }
    note.textContent = T.note[choice] || '';
    note.hidden = !T.note[choice];
    note.classList.toggle('is-bypass', choice === 'bypass');
    ok.textContent = choice === was ? T.confirm.ask : T.confirm[choice];
    ok.className = `btn ${choice === 'bypass' && was !== 'bypass' ? 'btn-danger-fill' : 'btn-primary'}`;
  }

  render();
  const modal = openModal(el, { initialFocus: () => group.querySelector('[aria-checked="true"]') });
  cancel.addEventListener('click', () => modal.close());
  el.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (ok.disabled) return;
    const change = {};
    if (choice !== was) change.mode = choice;
    if (more && input.value.trim() !== list.trim()) change.alwaysAsk = input.value.trim();
    if (Object.keys(change).length) {
      ok.disabled = true;
      const done = await setApprovals(change);
      ok.disabled = false;
      if (!done) return;
    }
    modal.close();
  });
  return modal;
}

export function initApprovals() {
  addToolRow(({ close }) => {
    if (!hasApprovals()) return null;
    const mode = approvalMode();
    const btn = h('button', { type: 'button', class: 'menu-item tool-row', role: 'menuitem', 'aria-haspopup': 'dialog', 'data-focus-key': 'tool-permissions' },
      icon('shieldCheck', 18), h('span', { class: 'tool-text' }, h('span', { class: 'tool-label' }, T.row), h('span', { class: 'tool-help' }, T.short[mode])),
      h('span', { class: `perm-mode${mode === 'ask' ? '' : ` is-${mode}`}` }, T.names[mode]));
    btn.addEventListener('click', () => { close(); openPermissions(); });
    return [h('div', { class: 'menu-sep', role: 'separator' }), btn];
  });
  addToolPill(() => {
    const mode = approvalMode();
    if (mode === 'ask') return null;
    const name = T.names[mode];
    const off = () => setApprovals({ mode: 'ask' });
    const cls = mode === 'bypass' ? ' is-bypass' : '';
    const open = h('button', { type: 'button', class: 'tool-pill-open', 'data-tip': T.help[mode], 'aria-label': `${T.title}: ${name}` }, icon('shieldCheck', 16), h('span', { class: 'tool-pill-label' }, name));
    open.addEventListener('click', openPermissions);
    const x = h('button', { type: 'button', class: 'tool-pill-x', 'aria-label': T.off(name), 'data-tip': 'Turn off' }, icon('x', 16));
    x.addEventListener('click', off);
    const round = h('button', { type: 'button', class: `tool-pill is-icon only-phone${cls}`, 'aria-label': T.on(name), 'data-tip': T.on(name) }, icon('shieldCheck', 16));
    round.addEventListener('click', off);
    return { key: mode, nodes: [h('span', { class: `tool-pill only-desktop${cls}` }, open, x), round] };
  });
}
