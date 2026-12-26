// How the user's always-on Mac starts Oracle (Oracle 3.10, oracle/serverstart.py): one row in
// Settings → Machines, only on a PC where such a Mac is set up.
import { api } from '../api.js';
import { h } from './dom.js';
import { confirmDialog } from './overlay.js';

const NAMES = { server: 'Server', interactive: 'Interactive', custom: 'Custom settings' };
const onOff = (v) => (v ? 'on' : 'off');

/** The state in one sentence. */
export const startLine = (s) => `${NAMES[s.mode] || NAMES.custom}: start at login ${onOff(s.startAtLogin)}, keep awake ${onOff(s.keepAwake)}, open the chat window ${onOff(s.openChatOnStartup)}.`;

export function serverStartRow(row) {
  const line = h('div', { class: 'row-desc', 'aria-live': 'polite' }, 'Server mode starts Oracle without a window; Interactive mode opens the chat. Both start it at login and keep the Mac awake for your other devices.');
  const button = (label) => h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, label);
  const check = button('Check');
  const server = button('Use Server');
  const inter = button('Use Interactive');
  server.hidden = inter.hidden = true;
  const all = [check, server, inter];
  const run = async (mode) => {
    all.forEach((b) => { b.disabled = true; });
    line.textContent = mode ? 'Changing it…' : 'Asking the Mac…';
    try {
      const s = mode ? await api.post('/api/server-start', { mode }) : await api.get('/api/server-start/state');
      line.textContent = startLine(s);
      server.hidden = s.mode === 'server';
      inter.hidden = s.mode === 'interactive';
    } catch (err) {
      line.textContent = err.message || 'The Mac didn’t answer.';
      server.hidden = inter.hidden = true;
    } finally {
      all.forEach((b) => { b.disabled = false; });
    }
  };
  const change = async (mode) => {
    if (await confirmDialog({ title: `Use ${NAMES[mode]} mode?`, confirm: 'Change',
      message: `At its next start, Oracle on the Mac ${mode === 'server' ? 'keeps the chat window closed' : 'opens the chat window'}. It also starts at login and keeps the Mac awake. What runs there now goes on.` })) run(mode);
  };
  check.addEventListener('click', () => run(''));
  server.addEventListener('click', () => change('server'));
  inter.addEventListener('click', () => change('interactive'));
  return row({ label: 'How your always-on Mac starts Oracle', desc: line, control: h('div', { class: 'server-start-buttons' }, check, server, inter), cls: 'wrap-control' });
}
