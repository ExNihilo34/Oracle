// The live monitor (Oracle 3.0): the words, numbers and graph lines the Monitor panel shows,
// from GET /api/monitor (oracle/app.py App.monitor). No DOM in here, so
// tests/web/monitor.test.mjs can run it.

export const POLL_MS = 2000; // how often the open panel asks
export const HISTORY = 60; // readings kept per graph (two minutes)
const GB = 1024 ** 3;

/** Does this Oracle have the monitor (an older one has no /api/monitor)? */
export const monitorSupported = (status) => Array.isArray(status?.features) && status.features.includes('monitor');

/** "14.5 GB" (one decimal below 100 GB). */
export function gb(bytes) {
  const n = (Number(bytes) || 0) / GB;
  return n >= 100 ? `${Math.round(n)} GB` : `${n.toFixed(1)} GB`;
}

const clamp01 = (x) => Math.max(0, Math.min(1, x));
const num = (x) => (typeof x === 'number' && Number.isFinite(x) ? x : null);

/**
 * The rows of one machine's reading: [{key, label, text, fraction (0..1 or null), warn}].
 * Memory always; the processor when it could be measured; each graphics card with what is
 * known of it (a Mac's GPU shares the memory, so its row says how much of it the GPU holds).
 */
export function machineRows(live) {
  const rows = [];
  const ram = live?.ram || {};
  const total = num(ram.totalBytes) || 0;
  const used = num(ram.usedBytes);
  if (total > 0 && used !== null) {
    const f = clamp01(used / total);
    rows.push({ key: 'ram', label: 'Memory', text: `${gb(used)} of ${gb(total)}`, fraction: f, warn: f >= 0.9 });
  }
  const cpu = num(live?.cpu?.percent);
  if (cpu !== null) rows.push({ key: 'cpu', label: 'Processor', text: `${Math.round(cpu)}%`, fraction: clamp01(cpu / 100), warn: false });
  (Array.isArray(live?.gpus) ? live.gpus : []).forEach((g, i) => {
    const pct = num(g?.percent);
    const gused = num(g?.usedBytes);
    const gtotal = num(g?.totalBytes) || 0;
    const parts = [];
    if (gused !== null && gtotal > 0) parts.push(`${gb(gused)} of ${gb(gtotal)}`);
    if (pct !== null) parts.push(`${Math.round(pct)}% busy`);
    const label = g?.vendor === 'apple' ? 'GPU' : (live.gpus.length > 1 ? `Graphics ${i + 1}` : 'Graphics');
    const memF = gused !== null && gtotal > 0 ? clamp01(gused / gtotal) : null;
    if (!parts.length) {
      rows.push({ key: `gpu${i}`, label, text: 'No live reading for this card', fraction: null, warn: false, title: g?.name || '' });
      return;
    }
    // The graph follows how busy the card is when that is known (memory moves only at a load).
    rows.push({ key: `gpu${i}`, label, text: parts.join(' · '), fraction: pct !== null ? clamp01(pct / 100) : memF,
      warn: memF !== null && memF >= 0.95, title: g?.name || '' });
  });
  return rows;
}

const speed = (tps) => (num(tps) !== null && tps > 0 ? `${tps >= 10 ? Math.round(tps) : tps.toFixed(1)} tokens/s` : '');

/**
 * What the models are doing on that machine, in one or two short lines:
 * {busy (a reply is being written or read), text, detail}.
 */
export function modelLine(live) {
  const m = live?.models || {};
  const replies = Array.isArray(m.replies) ? m.replies : [];
  const loaded = Array.isArray(m.loaded) ? m.loaded : [];
  const lentTo = Array.isArray(m.lentTo) ? m.lentTo : [];
  if (replies.length) {
    const r = replies[0];
    const name = r.name || r.model || 'the model';
    const more = replies.length > 1 ? ` (+${replies.length - 1} more)` : '';
    if (r.phase === 'reading') return { busy: true, text: `Reading the message${more}`, detail: name };
    const s = speed(r.tokensPerSecond);
    return { busy: true, text: `Writing a reply${s ? ` · ${s}` : ''}${more}`, detail: name };
  }
  if ((Number(m.forOthers) || 0) > 0) {
    const name = loaded.find((x) => x.state === 'loaded')?.name;
    return { busy: true, text: 'Answering for another machine', detail: name || '' };
  }
  const loading = loaded.find((x) => x.state === 'loading');
  if (loading) {
    const p = num(loading.progress);
    return { busy: true, text: `Loading${p !== null && p > 0 ? ` · ${Math.round(p * 100)}%` : '…'}`, detail: loading.name || '' };
  }
  const lend = lentTo.length ? `Lending its memory to ${lentTo.join(', ')}` : '';
  const ready = loaded.find((x) => x.state === 'loaded');
  const last = m.last && speed(m.last.tokensPerSecond) ? `last reply ${speed(m.last.tokensPerSecond)}` : '';
  if (ready) return { busy: Boolean(lend), text: lend || ['Idle', last].filter(Boolean).join(' · '), detail: ready.name || '' };
  const asleep = loaded.find((x) => x.state === 'sleeping');
  if (asleep) return { busy: Boolean(lend), text: lend || 'Asleep (wakes on the next message)', detail: asleep.name || '' };
  return { busy: Boolean(lend), text: lend || 'No model loaded', detail: '' };
}

/** {dot, text} for a machine that sent no reading (App.monitor / Cluster.live_all states). */
export function machineProblem(entry) {
  const dots = { offline: 'err', failed: 'err', old: 'warn', paused: '' };
  return { dot: dots[entry?.state] ?? 'warn', text: entry?.text || 'No reading.' };
}

/** Keeps the last HISTORY values of each graph, by "machine id:row key". */
export class History {
  constructor(size = HISTORY) { this.size = size; this.series = new Map(); }

  push(key, value) {
    let s = this.series.get(key);
    if (!s) { s = []; this.series.set(key, s); }
    s.push(value === null || value === undefined ? null : clamp01(value));
    if (s.length > this.size) s.splice(0, s.length - this.size);
    return s;
  }

  get(key) { return this.series.get(key) || []; }

  /** Forget the graphs of rows that weren't in the last reading (a machine went away). */
  keepOnly(keys) {
    for (const k of [...this.series.keys()]) if (!keys.has(k)) this.series.delete(k);
  }
}

/**
 * SVG path data for a small area graph of values 0..1, newest on the right, the full width
 * standing for `size` readings (so a new graph fills in from the right): {line, area}. Missing
 * readings (null) break the line.
 */
export function sparkPaths(values, w, h, size = HISTORY) {
  const step = w / Math.max(1, size - 1);
  const x0 = w - (values.length - 1) * step;
  const pad = 1; // (keeps a 0% or 100% line inside the box)
  const y = (v) => pad + (h - 2 * pad) * (1 - v);
  let line = '';
  let area = '';
  let run = [];
  const flush = () => {
    if (!run.length) return;
    const pts = run.length === 1 ? [run[0], [run[0][0] + 0.01, run[0][1]]] : run;
    const d = pts.map(([px, py], i) => `${i ? 'L' : 'M'}${px.toFixed(1)} ${py.toFixed(1)}`).join('');
    line += d;
    area += `${d}L${pts[pts.length - 1][0].toFixed(1)} ${h}L${pts[0][0].toFixed(1)} ${h}Z`;
    run = [];
  };
  values.forEach((v, i) => {
    if (v === null || v === undefined) { flush(); return; }
    run.push([x0 + i * step, y(v)]);
  });
  flush();
  return { line, area };
}
