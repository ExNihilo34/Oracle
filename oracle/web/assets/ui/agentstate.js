// Oracle 3.13: the words of Settings → Agents, from GET /api/agents (App.agents_view). No DOM in
// here, so tests/web/agents.test.mjs can run it.

export const AGENT_MODES = Object.freeze([
  { value: 'same', label: 'Same model only', help: 'Another machine answers only with its copy of the same model.' },
  { value: 'any', label: 'Any model', help: 'Another machine may also answer with a different, perhaps weaker, model.' },
  { value: 'off', label: 'This machine only', help: 'Its requests never go to another machine.' },
]);

/** The id that stands for programs on this computer without an API key (dispatch.AGENT_HERE). */
export const NO_KEY = 'pc';

export const modeOf = (view, id) => AGENT_MODES.find((m) => m.value === view?.modes?.[id]) || AGENT_MODES[0];

/** The setting agentModes with one agent's choice changed; agents that are gone are left out. */
export function withMode(view, id, value) {
  const known = new Set([NO_KEY, ...(view?.agents || []).map((a) => a.id)]);
  const out = Object.fromEntries(Object.entries(view?.modes || {}).filter(([k]) => known.has(k)));
  if (value === 'same') delete out[id];
  else out[id] = value;
  return out;
}

const names = (models) => models.map((m) => m.name).join(', ');

/** One machine in a line: {dot ('ok' | 'warn' | 'err' | ''), text}. here: the machine of this page. */
export function machineLine(m, { here = false } = {}) {
  const models = Array.isArray(m?.models) ? m.models : [];
  if (m?.state === 'down') return { dot: 'err', text: 'llama.cpp isn’t running here right now' };
  if (m?.state === 'away') return { dot: 'err', text: 'Can’t be used right now: check that it is on, runs Oracle and lends itself' };
  if (!models.length) return { dot: here ? 'ok' : 'warn', text: here ? 'No model loaded' : 'No model loaded: load one there so that it can help' };
  const state = m.state === 'busy' ? 'Busy' : 'Free';
  if (here) return { dot: 'ok', text: `${state} · ${names(models)}` };
  const same = models.some((x) => x.same);
  return { dot: same ? 'ok' : 'warn', text: `${state} · ${names(models)}${same ? '' : ' (not the model loaded here)'}` };
}

/** A request that moved: {title, text}. ago: the page's words for a time. */
export function movedLine(e, ago) {
  const why = e.why === 'down' ? 'llama.cpp here didn’t answer' : 'this machine was busy';
  const model = e.model ? ` with ${e.model}${e.same ? '' : ' (a different model)'}` : '';
  const end = { running: 'Being answered', done: 'Answered', failed: 'Not finished' }[e.state] || 'Sent';
  return { title: `${e.agent} → ${e.machine}`, text: `${end}${model}, because ${why} · ${ago}`, failed: e.state === 'failed' };
}
