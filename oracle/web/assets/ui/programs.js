// Programs a model started and left running (Oracle 3.7, oracle/commands.py): Settings → Tools lists
// them and stops them. Hidden while there are none.
import { api } from '../api.js';
import { h, keepFocus } from './dom.js';
import { runningPrograms } from './ownstate.js';
import { state } from './store.js';
import { toast } from './toasts.js';

const T = Object.freeze({
  heading: 'Running programs',
  note: 'Oracle started these after you allowed it. They end when you stop them or when Oracle closes.',
  stop: 'Stop',
  running: (since) => `Running since ${since}`,
});
const REFRESH_MS = 5000;

export function programsSettings(ctx, { row }) {
  if (!Array.isArray(state.status?.features) || !state.status.features.includes('commands')) return [];
  const body = h('div', { class: 'group-body' });
  const section = h('section', { class: 'group', hidden: true }, h('div', { class: 'group-label' }, h('span', {}, T.heading)), body,
    h('p', { class: 'group-note' }, T.note));
  let shown = '';

  function draw(data) {
    const list = runningPrograms(data);
    const sig = JSON.stringify(list);
    if (sig === shown) return;
    shown = sig;
    keepFocus(section, () => {
      section.hidden = !list.length;
      body.replaceChildren(...list.map((p) => {
        const first = p.command.trim().split('\n')[0];
        const stop = h('button', { type: 'button', class: 'btn btn-secondary btn-sm', 'aria-label': `Stop ${first}` }, T.stop);
        stop.addEventListener('click', async () => {
          stop.setAttribute('aria-disabled', 'true');
          try {
            draw(await api.post(`/api/programs/${encodeURIComponent(p.id)}/stop`, {}));
          } catch (err) {
            toast(err.message, { kind: 'error' });
            stop.removeAttribute('aria-disabled');
            load();
          }
        });
        const since = new Date(p.started * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
        return row({ label: h('div', { class: 'row-label mono' }, first), desc: `${T.running(since)} · ${p.folder}`, control: stop });
      }));
    });
  }
  async function load() {
    try {
      draw(await api.get('/api/programs'));
    } catch { /* (the next look may work) */ }
  }
  const timer = setInterval(load, REFRESH_MS);
  ctx.cleanup(() => clearInterval(timer));
  load();
  return [section];
}
