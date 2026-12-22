// Oracle 3.5: the words of the Monitor's "Jobs" and "Shared folder" parts and of the shared
// folder's row in Settings → Machines, from GET /api/jobs (App.jobs_view) and GET /api/shared
// (App.shared_view). No DOM in here, so tests/web/cluster.test.mjs can run it.

import { gb } from './monitorstate.js';

export const SHARE_WORK = Object.freeze([
  { value: 'off', label: 'Off', help: 'Every reply uses the chat’s model and waits its turn when that machine is busy.' },
  { value: 'same', label: 'Same model only', help: 'When the chat’s machine is busy, another machine that has the same model loaded writes the reply. Just as good, only sooner.' },
  { value: 'any', label: 'Any free machine', help: 'Also another model that is loaded on a free machine (the biggest first). The reply says which model wrote it.' },
]);

/** "12 s", "3 min", "1 h 5 min". */
export function ago(seconds) {
  const s = Math.max(0, Math.round(Number(seconds) || 0));
  if (s < 60) return `${s} s`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}`;
}

/** The Jobs part: {lines: [{title, text, busy}], empty, mode}. */
export function jobLines(view) {
  const jobs = Array.isArray(view?.jobs) ? view.jobs : [];
  const mode = SHARE_WORK.find((x) => x.value === view?.shareWork) || null;
  const lines = jobs.map((j) => {
    const where = j.machine ? ` on ${j.machine}` : '';
    const model = j.modelName ? `${j.modelName.replace(/ · [^·]+$/, '')}${where}` : '';
    const state = j.state === 'writing' ? 'Writing' : (j.council ? 'The council is working' : 'Waiting for the model');
    const parts = [state, model, ago(j.seconds)].filter(Boolean);
    let text = parts.join(' · ');
    if (j.routedFrom) text += ` (moved here: ${j.routedFromMachine || 'its own machine'} was busy)`;
    return { title: j.title || 'Untitled chat', text, busy: j.state === 'writing' };
  });
  return {
    lines,
    empty: lines.length ? '' : 'No replies are being written right now.',
    mode: mode ? `Share the work: ${mode.label.toLowerCase()}` : '',
  };
}

/** The shared folder in one or two lines: {dot ('ok' | 'warn' | 'err' | ''), text, detail}. */
export function sharedLine(view) {
  if (!view || view.on !== true) {
    return { dot: '', text: 'Shared folder: off', detail: 'Switch it on in Settings → Machines.' };
  }
  if (view.role === 'home') {
    if (view.missing) return { dot: 'err', text: 'Shared folder: not found', detail: view.path || '' };
    const files = Number(view.files) || 0;
    const size = files ? ` · ${gb(view.bytes || 0)}` : '';
    const copies = Array.isArray(view.copiedBy) ? view.copiedBy.map((c) => c.name).filter(Boolean) : [];
    const detail = copies.length ? `Kept here; copied on ${copies.join(', ')}` : 'Kept here; no other machine has copied it in the last 10 minutes';
    return { dot: 'ok', text: `Shared folder: ${files} file${files === 1 ? '' : 's'}${size}`, detail };
  }
  const m = view.mirror || {};
  const dots = { ok: 'ok', syncing: 'ok', alone: '', off: '', homeoff: 'warn', old: 'warn', offline: 'err', problem: 'err' };
  const files = Number(m.files) || 0;
  const head = m.state === 'ok' ? `Shared folder: ${files} file${files === 1 ? '' : 's'} in step` : 'Shared folder';
  return { dot: dots[m.state] ?? 'warn', text: head, detail: m.text || '' };
}
