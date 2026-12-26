// The speed of a model (Oracle 3.10, oracle/speed.py): the four modes in the model's settings, and
// the comparison that times them on this machine. What is faster differs per machine and model, so
// nothing is promised here before it was measured.
import { api } from '../api.js';
import { h, segmented } from './dom.js';
import { state } from './store.js';
import { toast } from './toasts.js';

export const MODES = Object.freeze([
  { value: '', mode: 'standard', label: 'Standard', desc: 'llama.cpp’s own choices.' },
  { value: 'eco', mode: 'eco', label: 'Eco', desc: 'Uses less of the processor and less memory, so the machine stays cooler. Replies can be slower.' },
  { value: 'fast', mode: 'fast', label: 'Fast', desc: 'Guesses words that already stand in the chat and checks each one. Helps with code, lists and rewriting.' },
  { value: 'turbo', mode: 'turbo', label: 'Turbo', desc: 'Guesses sooner and more at once. The quickest for text that repeats, but it can slow down new writing.' },
]);
export const T = Object.freeze({
  label: 'Speed',
  compare: 'Compare speeds',
  stop: 'Stop',
  help: 'Times six short tasks in every mode. It takes a few minutes and loads the model again for each mode; a message from you ends it.',
  use: (name) => `Use ${name}`,
  tooOld: 'This llama.cpp build only has some of the modes. Settings → llama.cpp updates it.',
});
const POLL_MS = 1500;
const nameOf = (mode) => MODES.find((m) => m.mode === mode)?.label || mode;

export const speedSupported = () => Array.isArray(state.status?.features) && state.status.features.includes('speed');

/** The words of a result: {rate, note}. */
export function resultText(r) {
  const rate = `${r.tokensPerSecond >= 10 ? Math.round(r.tokensPerSecond) : r.tokensPerSecond} tokens/s`;
  if (r.mode === 'standard') return { rate, note: 'The measure for the others' };
  if (r.faster) return { rate, note: `${r.gain}% faster` };
  return { rate, note: r.gain < -4 ? `${-r.gain}% slower` : 'About the same' };
}

/** What the comparison found, in one sentence. */
export function verdict(s) {
  if (s.message) return s.message;
  if (!s.fastest) return '';
  return s.fastest === 'standard' ? 'No mode was clearly faster than Standard with this model.' : `${nameOf(s.fastest)} is the fastest with this model here.`;
}

/** The rows of the model's settings. value: the saved mode; onPick(value) when another is chosen. */
export function speedRows(m, value, onPick, { row }) {
  if (!speedSupported()) return [];
  let now = value || '';
  const desc = h('div', { class: 'row-desc' });
  const say = () => { desc.textContent = (MODES.find((x) => x.value === now) || MODES[0]).desc; };
  const holder = h('div', {});
  const choose = (v) => { now = v; say(); onPick(v); };
  let offered = MODES;
  const drawChoice = () => holder.replaceChildren(segmented(offered.map(({ value: v, label }) => ({ value: v, label })), now, choose, { label: T.label }));
  say();
  drawChoice();

  const button = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, T.compare);
  const line = h('div', { class: 'row-desc', 'aria-live': 'polite' }, T.help);
  const results = h('div', { class: 'speed-results', hidden: true });
  const test = row({ label: T.compare, desc: h('div', {}, line, results), control: button });
  test.hidden = m.state !== 'loaded' && !m.current;
  let running = false;
  let timer = 0;
  const draw = (s) => {
    const have = Array.isArray(s.supported) ? MODES.filter((x) => s.supported.includes(x.mode)) : MODES;
    if (have.length !== offered.length) { offered = have.some((x) => x.value === now) ? have : [...have, MODES.find((x) => x.value === now)]; drawChoice(); if (have.length > 1) desc.append(` ${T.tooOld}`); }
    const mine = s.modelId === m.id;
    running = !!s.running && mine;
    button.textContent = running ? T.stop : T.compare;
    button.disabled = !!s.running && !mine;
    line.textContent = running ? `Trying ${nameOf(s.mode)}… ${s.step} of ${s.steps}` : (mine && verdict(s)) || T.help;
    const rows = mine && Array.isArray(s.rows) ? s.rows : [];
    results.hidden = !rows.length;
    results.replaceChildren(...rows.map((r) => {
      const t = resultText(r);
      return h('div', { class: `speed-row${r.mode === s.fastest ? ' is-best' : ''}` }, h('span', {}, nameOf(r.mode)), h('span', { class: 'tnum' }, t.rate), h('span', {}, t.note));
    }));
    const best = MODES.find((x) => x.mode === s.fastest);
    if (!running && mine && best && best.value !== now) {
      const use = h('button', { type: 'button', class: 'link-btn' }, T.use(best.label));
      use.addEventListener('click', () => { now = best.value; drawChoice(); choose(best.value); use.remove(); });
      results.append(use);
    }
  };
  const poll = async (first = false) => {
    clearTimeout(timer);
    if (!first && !test.isConnected) return;
    try { draw(await api.get('/api/models/speed')); } catch { /* asked again below */ }
    if (running) timer = setTimeout(poll, POLL_MS);
  };
  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      draw(running ? await api.del('/api/models/speed') : await api.post('/api/models/speed', { id: m.id }));
      if (running) timer = setTimeout(poll, POLL_MS);
    } catch (err) {
      toast(err.message, { kind: 'error' });
      button.disabled = false;
    }
  });
  poll(true);
  return [row({ label: T.label, desc, control: holder, cls: 'wrap-control' }), test];
}
