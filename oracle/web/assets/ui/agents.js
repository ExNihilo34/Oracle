// Settings → Agents (Oracle 3.13, docs/dev/CLUSTER.md): which machine answers the programs that use
// this one through the API (oracle/dispatch.py). GET /api/agents gives what is shown; the settings
// agentShare, agentFailover and agentModes change it, on the machine itself only.
import { api } from '../api.js';
import { h, keepFocus, timeAgo } from './dom.js';
import { state } from './store.js';
import { toast } from './toasts.js';
import { onPC } from './access.js';
import { AGENT_MODES, NO_KEY, machineLine, modeOf, movedLine, withMode } from './agentstate.js';

const T = Object.freeze({
  title: 'Agents',
  intro: 'Agents are your other programs that use Oracle’s models with an API key. When this machine is busy or its AI stops, another of your machines can answer them. Requests only go to machines you paired, never to a paid service.',
  share: 'Share requests when busy',
  shareHelp: 'While this machine is answering something else, a free machine answers.',
  failover: 'Take over when llama.cpp stops',
  failoverHelp: 'When llama.cpp on this machine isn’t running or crashes before an answer has begun, another machine answers. If this whole computer is off, your agents can’t reach Oracle.',
  noKey: 'Programs without a key',
  noKeyHelp: 'Programs on this computer that don’t send an API key.',
  none: 'No agents have a key yet',
  noneHelp: 'Give each agent its own key, so you can choose for each one.',
  phone: 'This can be changed on the computer that runs Oracle.',
  machinesNote: 'Only a model that is already loaded there is used, and only when the request fits its context size.',
  here: 'This machine',
});

const when = (e) => timeAgo(new Date(e.at * 1000).toISOString());

/** kit: {row, group, pageHead, errorBox, selectControl, settingSwitch, saveSettings} of ui/settings.js. */
export function agentsPage(ctx, { row, group, pageHead, errorBox, selectControl, settingSwitch, saveSettings }) {
  const pc = onPC(state.auth);
  const body = h('div', {}, h('div', { class: 'page-loading' }, h('div', { class: 'skeleton-block', style: { height: '112px' } })));
  let view = null;
  let shown = '';

  async function load() {
    try {
      view = await api.get('/api/agents');
    } catch (err) {
      if (!view) body.replaceChildren(errorBox(err.message, load));
      return;
    }
    const sig = JSON.stringify([view, (view.recent || []).map((e) => when(e))]);
    if (sig === shown) return;
    shown = sig;
    keepFocus(body, draw);
  }

  async function setMode(id, value) {
    try {
      await saveSettings({ agentModes: withMode(view, id, value) });
    } catch (err) {
      toast(err.message, { kind: 'error' });
      shown = '';
    }
    load();
  }

  const go = (label, tab) => {
    const b = h('button', { type: 'button', class: 'btn btn-secondary btn-sm', 'data-focus-key': `agents-${tab}` }, label);
    b.addEventListener('click', () => ctx.show(tab));
    return b;
  };

  function toggle(key, label, desc) {
    const isOn = view[key === 'agentShare' ? 'share' : 'failover'] === true;
    return row({ label, desc, control: pc ? settingSwitch(key, label) : h('span', { class: 'row-value' }, isOn ? 'On' : 'Off') });
  }

  function agentRow(id, name, extra) {
    const mode = modeOf(view, id);
    const btn = pc ? selectControl(AGENT_MODES.map(({ value, label }) => ({ value, label })), mode.value, (v) => setMode(id, v), `Who may answer ${name}`)
      : h('span', { class: 'row-value' }, mode.label);
    btn.dataset.focusKey = `agent-${id}`;
    return row({ label: name, desc: [extra, mode.help].filter(Boolean).join(' '), control: btn });
  }

  function machineRow(m, here) {
    const s = machineLine(m, { here });
    return row({ label: here ? `${m.name} (${T.here.toLowerCase()})` : m.name,
      desc: h('div', { class: 'row-desc machine-state' }, h('span', { class: `dot ${s.dot}`.trim(), 'aria-hidden': 'true' }), h('span', {}, s.text)) });
  }

  function draw() {
    const agents = view.agents || [];
    const machines = view.machines || [];
    const recent = view.recent || [];
    body.replaceChildren(
      group('When this machine can’t answer', [toggle('agentShare', T.share, T.shareHelp), toggle('agentFailover', T.failover, T.failoverHelp)],
        { note: pc ? undefined : T.phone }),
      group('Your agents', [
        ...agents.map((a) => agentRow(a.id, a.name, a.lastSeen ? `Last used ${timeAgo(a.lastSeen)}.` : '')),
        agents.length ? null : row({ label: T.none, desc: T.noneHelp }),
        agentRow(NO_KEY, T.noKey, T.noKeyHelp),
      ], { action: pc ? go('Manage keys', 'iphone') : null }),
      group('Your machines now', [machineRow(view.here, true), ...machines.map((m) => machineRow(m, false)),
        machines.length ? null : row({ label: 'No other machines yet', desc: 'Pair another computer first. Until then this machine answers everything.' })],
      { note: T.machinesNote, action: go('Machines', 'machines') }),
      group('Requests that moved', recent.length
        ? recent.map((e) => { const l = movedLine(e, when(e)); return row({ label: l.title, desc: l.text }); })
        : [row({ label: 'None since Oracle started', desc: 'When another machine answers an agent, it is listed here. What was asked is never shown or kept.' })]),
    );
  }

  load();
  const poll = setInterval(load, 5000);
  ctx.cleanup(() => clearInterval(poll));
  return h('div', {}, pageHead(T.title), h('p', { class: 'page-intro' }, T.intro), body);
}
