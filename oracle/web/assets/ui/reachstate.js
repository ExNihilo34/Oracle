// Working on your other machines (Oracle 3.3, oracle/reach.py): what the page reads from the
// status and the words it shows. No DOM here, so node can test it (tests/web/reach.test.mjs).
//
// Status.reach comes from the machine that keeps the chats (while this machine shows another
// one's chats: from that one): {machines: [{id, name, online, shares, folders, screen,
// screenWhy}], screens: {chatId: machineId}, running: {chatId: machine name}}.
import { state } from './store.js';

export const T = Object.freeze({
  row: (name) => `Screen of ${name}`,
  help: 'Asks you here before each action',
  just: (name) => `Just ask: “on ${name}, open …”`,
  heading: 'Other machines',
  commands: (name) => `Commands on ${name}`,
  commandsHelp: (name) => `This chat can run commands on ${name}. Each step says on which computer it ran.`,
  noCommands: 'Commands can’t run in this chat',
  commandsAway: (name) => `${name} is off, asleep or not connected, so no command can run on it now.`,
  pill: (name) => `Screen: ${name}`,
  draft: 'Send a first message in this chat, then switch this on.',
  offline: (name) => `${name} doesn’t answer right now.`,
  notShared: (name) => `Not switched on there yet: on ${name}, open Settings → Machines → “Let my other machines work on this one”.`,
  why: (name, why) => `${name} can’t be used right now: ${why}.`,
  withLocal: 'Not while screen control of this machine is on in this chat.',
  allow: 'Allow', skip: 'Skip', cont: 'Continue', stop: 'Stop',
  waitingHere: 'Answer here, or on the bar at the bottom of that computer’s screen.',
  waiting: (name) => `Answer here, or on the bar at the bottom of ${name}’s screen.`,
  elsewhere: 'On your other machines',
  elsewhereNote: 'These folders are on another machine, which lets this one use them. They are added, changed and removed on that machine, in its Settings → Machines.',
});

/** The answers to a question of a run on another machine's screen (steps.js draws them). */
export const SCREEN_ANSWERS = Object.freeze([
  { answer: 'allow', label: T.allow, cls: 'btn-primary' },
  { answer: 'deny', label: T.skip, cls: 'btn-secondary' },
]);
export const PAUSE_ANSWERS = Object.freeze([
  { answer: 'allow', label: T.cont, cls: 'btn-primary' },
  { answer: 'deny', label: T.stop, cls: 'btn-secondary' },
]);

/** Can the machine that keeps the chats work on other machines at all (Status.features)? */
export function hasReach(status = state.status) {
  const f = status?.features;
  return Array.isArray(f) && f.includes('reach');
}

/** The paired machines and what each one lets the chats use. */
export function reachMachines(status = state.status) {
  const list = hasReach(status) ? status?.reach?.machines : null;
  return Array.isArray(list) ? list.filter((m) => m && typeof m.id === 'string' && typeof m.name === 'string') : [];
}

/** The machines that let the chats run commands on them, also those that don't answer now ({..., away}). */
export function commandMachines(status = state.status) {
  return reachMachines(status).filter((m) => m.commands === true || m.commandsAway === true)
    .map((m) => ({ ...m, away: m.commands !== true }));
}

/** Why no chat can run a command now ('': one can, or the machine that keeps the chats is older than 3.12). */
export function noCommands(status = state.status) {
  const why = hasReach(status) ? status?.reach?.noCommands : '';
  return typeof why === 'string' ? why : '';
}

/** The machine whose screen this chat is switched on for: {id, name} or null. */
export function remoteScreen(chat = state.chat, status = state.status) {
  if (!chat || chat._draft || typeof chat.id !== 'string' || !hasReach(status)) return null;
  const screens = status?.reach?.screens;
  const id = screens && typeof screens === 'object' ? screens[chat.id] : null;
  if (typeof id !== 'string' || !id) return null;
  const m = reachMachines(status).find((x) => x.id === id);
  return { id, name: m?.name || 'another machine' };
}

/** Why a machine's screen row can't be switched on now: null, or {text}. */
export function screenBlocked(machine, { draft = false, localScreen = false } = {}) {
  if (localScreen) return { text: T.withLocal };
  if (draft) return { text: T.draft };
  if (!machine.online) return { text: T.offline(machine.name) };
  if (!machine.screen) return { text: T.notShared(machine.name) };
  if (machine.screenWhy) return { text: T.why(machine.name, machine.screenWhy) };
  return null;
}

/** Is this step one of a run on another machine's screen? */
export function isRemoteStep(step) {
  return !!step && step.kind === 'screen' && typeof step.remote === 'string' && !!step.remote;
}

/**
 * The buttons of a screen step that waits (null: it has none). A step gets them when the person is not
 * at the computer whose screen it is: another machine's (Oracle 3.3), or this one from a phone (3.12).
 */
export function remoteAnswers(step) {
  if (!step || step.kind !== 'screen' || step.status !== 'waiting' || typeof step.askId !== 'string' || !step.askId) return null;
  return step.askKind === 'pause' ? PAUSE_ANSWERS : SCREEN_ANSWERS;
}
