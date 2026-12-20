// The Monitor panel (Oracle 3.0): live memory, processor and graphics use of this machine and
// each paired one, with a small graph of the last two minutes, and what the models are doing.
// It asks GET /api/monitor every POLL_MS, and only while it is open, on screen and the page is
// visible: closed or hidden, it costs nothing (and the PC measures nothing for it).
import { h, clear } from './dom.js';
import { api } from '../api.js';
import { POLL_MS, machineRows, modelLine, machineProblem, History, sparkPaths } from './monitorstate.js';

const SVG = 'http://www.w3.org/2000/svg';
const W = 100; // (the graph's own units; it stretches to the panel's width)
const H = 18;

function svg(tag, attrs = {}) {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  return el;
}

/** One row: label and value on a line, the graph under it. Updated in place. */
function makeRow() {
  const label = h('span', { class: 'mon-label' });
  const value = h('span', { class: 'mon-value' });
  const area = svg('path', { class: 'mon-area' });
  const line = svg('path', { class: 'mon-line' });
  const graph = svg('svg', { class: 'mon-graph', viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', 'aria-hidden': 'true' });
  graph.append(area, line);
  const el = h('div', { class: 'mon-row' }, h('div', { class: 'mon-head' }, label, value), graph);
  return {
    el,
    update(row, values) {
      label.textContent = row.label;
      value.textContent = row.text;
      el.title = row.title ? `${row.title}: ${row.text}` : `${row.label}: ${row.text}`;
      el.classList.toggle('is-warn', Boolean(row.warn));
      graph.style.display = row.fraction === null && !values.some((v) => v !== null) ? 'none' : '';
      const { line: dl, area: da } = sparkPaths(values, W, H);
      line.setAttribute('d', dl);
      area.setAttribute('d', da);
    },
  };
}

/** One machine's card. */
function makeCard() {
  const dot = h('span', { class: 'dot' });
  const name = h('span', { class: 'mon-name' });
  const rowsEl = h('div', { class: 'mon-rows' });
  const activity = h('div', { class: 'mon-activity' });
  const detail = h('div', { class: 'mon-detail' });
  const note = h('div', { class: 'mon-note' });
  const el = h('section', { class: 'mon-card' }, h('div', { class: 'mon-title' }, dot, name), rowsEl, activity, detail, note);
  const rows = new Map();
  return {
    el,
    update(entry, history, keep) {
      name.textContent = entry.self ? `${entry.name || 'This machine'} (this one)` : (entry.name || 'Machine');
      if (entry.state !== 'ok' || !entry.live) {
        const p = machineProblem(entry);
        dot.className = `dot ${p.dot}`.trim();
        rowsEl.hidden = true;
        activity.hidden = true;
        detail.hidden = true;
        note.hidden = false;
        note.textContent = p.text;
        return;
      }
      const live = entry.live;
      const ml = modelLine(live);
      dot.className = `dot ok${ml.busy ? ' pulse' : ''}`;
      rowsEl.hidden = false;
      note.hidden = true;
      const seen = new Set();
      for (const row of machineRows(live)) {
        const key = `${entry.id}:${row.key}`;
        keep.add(key);
        seen.add(row.key);
        const values = history.push(key, row.fraction);
        let r = rows.get(row.key);
        if (!r) { r = makeRow(); rows.set(row.key, r); }
        rowsEl.append(r.el); // (keeps the order of the reading)
        r.update(row, values);
      }
      for (const [k, r] of rows) if (!seen.has(k)) { r.el.remove(); rows.delete(k); }
      activity.hidden = false;
      activity.textContent = ml.text;
      activity.classList.toggle('is-busy', ml.busy);
      detail.hidden = !ml.detail;
      detail.textContent = ml.detail;
    },
  };
}

/**
 * The panel. Returns {el, setOpen(open)}: open means the user wants to see it; it still asks
 * the PC only while it is actually on screen.
 */
export function createMonitor() {
  const history = new History();
  const cards = new Map();
  const list = h('div', { class: 'mon-list', 'aria-live': 'off' });
  const error = h('div', { class: 'mon-note', hidden: true });
  const el = h('div', { class: 'monitor', role: 'region', 'aria-label': 'Monitor', hidden: true }, list, error);
  let open = false;
  let onScreen = false;
  let timer = null;
  let inFlight = false;

  const running = () => open && onScreen && document.visibilityState === 'visible';

  async function tick() {
    timer = null;
    if (!running() || inFlight) return;
    inFlight = true;
    try {
      const res = await api.get('/api/monitor');
      render(Array.isArray(res?.machines) ? res.machines : []);
      error.hidden = true;
    } catch (e) {
      error.hidden = false;
      error.textContent = e?.message || 'The reading failed.';
    } finally {
      inFlight = false;
    }
    if (running()) timer = setTimeout(tick, POLL_MS);
  }

  function render(machines) {
    const keep = new Set();
    const ids = new Set();
    for (const m of machines) {
      const id = String(m.id || m.name || '');
      ids.add(id);
      let c = cards.get(id);
      if (!c) { c = makeCard(); cards.set(id, c); }
      list.append(c.el);
      c.update({ ...m, id }, history, keep);
    }
    for (const [id, c] of cards) if (!ids.has(id)) { c.el.remove(); cards.delete(id); }
    history.keepOnly(keep);
  }

  function sync() {
    if (running()) {
      if (!timer && !inFlight) tick();
    } else if (timer) {
      clearTimeout(timer);
      timer = null;
    }
  }

  if (typeof IntersectionObserver === 'function') {
    new IntersectionObserver((entries) => {
      onScreen = entries.some((e) => e.isIntersecting);
      sync();
    }).observe(el);
  } else {
    onScreen = true;
  }
  document.addEventListener('visibilitychange', sync);

  return {
    el,
    setOpen(value) {
      open = Boolean(value);
      el.hidden = !open;
      if (!open) {
        // (a graph with a gap of minutes would mislead: start afresh next time)
        clear(list);
        cards.clear();
        history.keepOnly(new Set());
      }
      sync();
    },
  };
}
