// What the line under the message box says about the model (ui/composer.js), worked out from the
// status alone so it can be tested without a page (tests/web/modelline.test.mjs).
//
// kind:
//   ''          nothing to say: the model is ready (or there is no status yet)
//   'loading'   the model is loading (the line shows how far)
//   'none'      no model is chosen yet
//   'failed'    the model couldn't load
//   'stopped'   this machine's llama.cpp stopped with a problem, so nothing can load (Settings →
//               llama.cpp says why). Not while another machine's chats are shown: the model is then
//               that machine's, and this one's llama.cpp doesn't answer.
//   'starting'  llama.cpp is starting (again)
//   'waiting'   the same, but it takes long: a Mac holds it until a question on its screen is answered
//   'unloaded'  the model isn't in memory: it loads when a message is sent ("Load now" loads it at once).
//               With a message when Oracle had to unload it (a machine stopped lending its memory).
//   'idle'      llama.cpp unloaded it because it wasn't used for a while ("Free GPU memory when idle"):
//               it loads again by itself with the next message

/** This machine's llama.cpp as far as the chats are concerned: {} while another machine's chats are
 * shown (Settings → Machines), since the model is then that machine's. */
function ownServer(status) {
  return status?.sync?.state === 'linked' ? {} : status?.server || {};
}

/** Why this machine's llama.cpp stopped ('' when it is fine, or while another machine's chats are
 * shown). While it is stopped, the models it lists (downloads, other machines') are missing from
 * the lists: Settings → Models and the model picker say so instead of "No models yet". */
export function serverProblem(status) {
  const server = ownServer(status);
  return server.state === 'error' ? String(server.message || 'llama.cpp stopped.') : '';
}

/** @returns {{kind: string, message?: string}} */
export function modelLine(status) {
  if (!status) return { kind: '' };
  const m = status.model || {};
  const server = ownServer(status);
  if (m.state === 'loading') return { kind: 'loading' };
  if (!m.id) return { kind: 'none' };
  if (m.state === 'failed') return { kind: 'failed' };
  if (server.state === 'error') return { kind: 'stopped', message: serverProblem(status) };
  if (server.state === 'starting' || server.state === 'restarting') return { kind: server.waiting ? 'waiting' : 'starting' };
  if (m.state === 'sleeping') return { kind: 'idle' };
  // ("stopped" without a problem is the moment before llama.cpp starts, or Oracle quitting: the
  // model isn't said to be unloaded then, since a start that loads it is usually on its way.)
  if (m.state === 'unloaded' && server.state !== 'stopped') return m.message ? { kind: 'unloaded', message: String(m.message) } : { kind: 'unloaded' };
  return { kind: '' };
}

/** The model is out of memory or can't answer right now: the model button looks switched off. */
export function modelIdle(kind) {
  return kind === 'unloaded' || kind === 'idle' || kind === 'stopped' || kind === 'starting' || kind === 'waiting';
}

/** The words of the line for the kinds that have fixed words (the others show progress or a name). */
export const MODEL_LINE_TEXT = {
  unloaded: 'Model unloaded · loads when you send',
  idle: 'Model unloaded while idle · loads when you send',
  starting: 'Starting llama.cpp…',
  waiting: 'llama.cpp waits · check the Mac’s screen',
  stopped: 'llama.cpp stopped, so no model can load',
};

/** Settings → Models and the model picker while llama.cpp is stopped. */
export const MODELS_HIDDEN_TEXT = 'llama.cpp isn’t running, so Oracle can’t list the models it downloaded or the ones on your other machines. Nothing was deleted.';

/**
 * The other machine a model runs on ({id, name}; Settings → Machines), or null for this one's.
 * `where` (Oracle 3.1.1) comes with the list of a machine that shows another one's chats: there the
 * list is the other one's, so its own models run on that machine and this machine's run here.
 */
export function machineOf(m) {
  if (m && 'where' in m) return m.where && m.where.id ? m.where : null;
  return m && m.source === 'machine' && m.machine && m.machine.id ? m.machine : null;
}
