// The context size of the model (how much of the chat it can see at once): the words, the pure
// helpers and the call to the PC for the Context button of the message box (ui/contextpicker.js).
// No DOM here, so tests/web/context.test.mjs runs it in node.
//
// The size belongs to the model, not to a chat: POST /api/models/context {id, contextSize} keeps
// its other settings (0 = Auto, -1 = Max, else tokens). A loaded model loads again with it, now or
// once the reply it is writing is finished (the answer's "notice" says so). Status.model carries
// contextSetting (the choice), contextMax (the most it takes) and contextSize (the real size while
// it is loaded). Shown only when the PC lists "context" in Status.features.
import { api } from '../api.js';
import { state } from './store.js';

export const T = Object.freeze({
  title: 'Context size',
  tip: 'How much of the chat the model can see at once',
  footnote: 'How much of the chat the model can see at once, for this model in every chat. Bigger uses more memory. Changing it reloads the model.',
  footnoteBusy: 'For this model in every chat. The model reloads once the reply being written is finished.',
  noModel: 'Choose a model first.',
});

/** The fixed sizes the menu offers (tokens), besides Auto and Max. */
export const SIZES = Object.freeze([8192, 16384, 32768, 65536, 131072, 262144]);
export const AUTO = 0;
export const MAX = -1;

/** Does this PC's Oracle have the Context button (Status.features)? */
export function contextSupported(status = state.status) {
  const f = status?.features;
  return Array.isArray(f) && f.includes('context');
}

const posInt = (v) => (Number.isInteger(v) && v > 0 ? v : 0);

/** 16384 -> "16K", 1048576 -> "1M", 40960 -> "40K", 0 -> "". */
export function shortSize(tokens) {
  const n = posInt(tokens);
  if (!n) return '';
  if (n >= 1048576 && n % 1048576 === 0) return `${n / 1048576}M`;
  if (n >= 1024) {
    const k = n / 1024;
    return `${Number.isInteger(k) ? k : Math.round(k)}K`;
  }
  return String(n);
}

/** The context facts of the current model: {id, name, setting, max, live, state}. */
export function modelContext(model = state.status?.model) {
  const m = model || {};
  const s = m.contextSetting;
  return {
    id: typeof m.id === 'string' ? m.id : '',
    name: typeof m.name === 'string' ? m.name : '',
    setting: s === MAX || posInt(s) ? s : AUTO,
    max: posInt(m.contextMax),
    live: m.state === 'loaded' || m.state === 'sleeping' ? posInt(m.contextSize) : 0,
    state: m.state || '',
  };
}

/** The word for a choice: "Auto", "Max" or "16K". */
export function choiceLabel(value) {
  if (value === MAX) return 'Max';
  return posInt(value) ? shortSize(value) : 'Auto';
}

/** What the button shows: the real size when it is known, else the choice. */
export function buttonLabel(ctx = modelContext()) {
  if (ctx.live) return shortSize(ctx.live);
  if (ctx.setting === MAX && ctx.max) return shortSize(ctx.max);
  return choiceLabel(ctx.setting);
}

/** The tip and the accessible name of the button. */
export function buttonTip(ctx = modelContext()) {
  const chosen = choiceLabel(ctx.setting);
  if (ctx.live && shortSize(ctx.live) !== chosen) return `Context: ${chosen} (${shortSize(ctx.live)} now)`;
  return `Context: ${chosen === 'Max' && ctx.max ? `Max (${shortSize(ctx.max)})` : chosen}`;
}

function sizeHelp(n) {
  if (n <= 8192) return 'Least memory, short chats';
  if (n <= 16384) return 'Everyday chats';
  if (n <= 32768) return 'Long chats and project files';
  if (n <= 65536) return 'Long documents, more memory';
  return 'Very long, lots of memory';
}

/**
 * The menu rows: [{value, label, help}]. Auto first, then the fixed sizes this model takes (below
 * its maximum when that is known), then Max. The current choice is always listed, even an
 * unusual number chosen in Settings.
 */
export function choices(ctx = modelContext()) {
  const rows = [{ value: AUTO, label: 'Auto', help: 'Default context size' }];
  const sizes = SIZES.filter((n) => !ctx.max || n < ctx.max);
  if (posInt(ctx.setting) && !sizes.includes(ctx.setting) && (!ctx.max || ctx.setting < ctx.max)) {
    sizes.push(ctx.setting);
    sizes.sort((a, b) => a - b);
  }
  for (const n of sizes) rows.push({ value: n, label: shortSize(n), help: sizeHelp(n) });
  rows.push({
    value: MAX,
    label: ctx.max ? `Max (${shortSize(ctx.max)})` : 'Max',
    help: 'The most this model takes',
  });
  return rows;
}

/** Which row is ticked: an exact size equal to the model's maximum ticks Max. */
export function checkedValue(ctx = modelContext()) {
  if (posInt(ctx.setting) && ctx.max && ctx.setting >= ctx.max) return MAX;
  return ctx.setting;
}

/**
 * Change the context size of the current model. Returns {ok, notice} — notice: the PC's sentence
 * when the reload waits for a reply. Errors go to onError (a sentence) and give {ok: false}.
 */
export async function setContext(value, { model = state.status?.model, onError } = {}) {
  const id = model?.id;
  if (!id) {
    onError?.(T.noModel);
    return { ok: false, notice: '' };
  }
  try {
    const res = await api.post('/api/models/context', { id, contextSize: value });
    return { ok: true, notice: typeof res?.notice === 'string' ? res.notice : '' };
  } catch (err) {
    onError?.(err?.message || "The context size couldn't be changed.");
    return { ok: false, notice: '' };
  }
}

/** The toast after a change: what happens next, in words. */
export function changedLine(value, ctx = modelContext(), notice = '') {
  if (notice) return notice;
  const size = value === MAX && ctx.max ? `Max (${shortSize(ctx.max)})` : choiceLabel(value);
  if (ctx.state === 'loaded' || ctx.state === 'loading' || ctx.state === 'sleeping') {
    return `Reloading ${ctx.name || 'the model'} with a context size of ${size}…`;
  }
  return `Context size ${size}. It applies when ${ctx.name || 'the model'} loads.`;
}

/** The sentence when the model failed to load after a bigger size was chosen. */
export function failedLine(ctx = modelContext()) {
  return `${ctx.name || 'The model'} couldn't load with this context size. It may need more memory than is free: pick a smaller size.`;
}
