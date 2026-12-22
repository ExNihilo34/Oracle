// The Council (Oracle 2.3, oracle/council.py): several local models work on a reply together. The
// words, the pure helpers and the calls to the PC; no DOM here, so tests/web/council.test.mjs runs
// it in node. The button and menu of the message box are in ui/councilpicker.js, the council of a
// reply in ui/councilpanel.js, and Settings → Council in ui/councilsettings.js.
//
// The style belongs to the open chat (Chat.council, absent = Off; PATCH /api/chats/{id}
// {"council": ...}). On the new-chat screen it is kept in state.draftCouncil until the chat is made
// (until then the setting councilDefault applies), then it goes with the first send. Every send,
// regenerate and queued message carries the style the button shows. All of it only when the PC
// lists "council" in Status.features and the setting "council" (the button) is not off.
//
// The lineups (who sits in which seat, for each style) are the setting councilLineups; the PC
// checks every change and answers 400 with a sentence when one can't be kept.
import { api } from '../api.js';
import { state, set, notify } from './store.js';

export const STYLES = Object.freeze(['off', 'merge', 'review', 'debate', 'route', 'triumvirate', 'magi']);
/** The styles with seats of their own (all but Off). */
export const STORED_STYLES = Object.freeze(STYLES.slice(1));
/** Seats that can be added and removed (1 to 8) and given any role. */
export const FLEX_STYLES = Object.freeze(['merge', 'review', 'debate', 'route']);
/** Exactly three seats, one per role. */
export const FIXED_STYLES = Object.freeze(['triumvirate', 'magi']);
/** Styles with a chair: a model that combines (Merge, Debate), picks (Route) or proposes (Magi). */
export const CHAIR_STYLES = Object.freeze(['merge', 'debate', 'route', 'magi']);
export const MIN_SEATS = 1;
export const MAX_SEATS = 8;
export const MAX_NAME = 40;
export const MAX_INSTRUCTIONS = 600;
export const LENGTHS = Object.freeze(['short', 'normal', 'long']);

export const T = Object.freeze({
  title: 'Council',
  tip: 'Let several models answer together',
  footnote: 'For this chat. A council takes longer than one model: each seat writes first.',
  seatsLink: 'Seats and models',
  chatModel: 'The chat’s model',
  chatModelHelp: 'Whichever model the chat uses when you send',
  notInstalled: 'not on this computer',
  cantUse: 'can’t be used',
  seatModelGone: 'This model isn’t on this computer any more.',
  seatModelBroken: 'llama.cpp can’t use this model.',
  seatSitsOut: 'The seat sits out until you choose another one.',
  seatStandIn: 'The chat’s model takes this seat until you choose another one.',
  chairStandIn: 'The chat’s model chairs until you choose another one.',
  intro: 'Several models work on a reply together. Pick a style for a chat with the Council button in the message box; here you choose who sits on each style’s council.',
  sameModel: (names) => `${names} use the same model. The Triumvirate works best with a different model in each role, so that each one catches what the others miss.`,
  sameModelAll: 'All three roles use the same model. The Triumvirate works best with a different model in each role, so that each one catches what the others miss.',
  customNeedsWords: 'Tell this seat how to work: a custom role needs its own instructions.',
  oneMemory: 'Your PC keeps one model in memory at a time, so seats with different models take turns. Seats that share a model are quickest.',
  manyMemory: (n) => `Up to ${n} models stay in memory together, so seats with different models wait less. Seats that share a model are still quickest.`,
});

// help: a sentence for Settings (oracle/council.py STYLE_WORDS); short: one line of the menu.
const WORDS = Object.freeze({
  off: { label: 'Off', help: 'One model answers', short: 'One model answers' },
  merge: { label: 'Merge', help: 'Every seat answers, the chair combines the answers', short: 'Every seat answers; the chair combines' },
  review: { label: 'Review', help: 'Seat 1 drafts, the others critique, seat 1 revises', short: 'Seat 1 drafts; the others critique it' },
  debate: { label: 'Debate', help: 'Seats answer, read each other, improve; the chair combines', short: 'Seats improve after reading each other' },
  route: { label: 'Route', help: 'The chair picks the best seat for each question', short: 'The chair picks the best seat each time' },
  triumvirate: { label: 'Triumvirate', help: 'Builder, Reviewer and Optimizer: contract, build, review, fix, optimize', short: 'Contract, build, review, fix, optimize' },
  magi: { label: 'Magi', help: 'Three judges vote on a proposed reply; the bar rises with the stakes', short: 'Three judges vote on the reply' },
});

/** The roles of the four flexible styles (oracle/council.py ROLES): label and a short line. */
export const ROLES = Object.freeze({
  analyst: { label: 'Analyst', help: 'Careful and step by step; checks facts, numbers and logic' },
  creative: { label: 'Creative', help: 'Looks for other angles and better ideas' },
  skeptic: { label: 'Skeptic', help: 'Looks for what could be wrong, missing or risky' },
  expert: { label: 'Expert', help: 'A seasoned practitioner: practical and precise' },
  teacher: { label: 'Teacher', help: 'Plain words, a clear order, a short example' },
  custom: { label: 'Custom', help: 'Works the way you describe' },
});
export const ROLE_KEYS = Object.freeze(Object.keys(ROLES));

/** The fixed roles of the Triumvirate and the Magi, in the order of their seats. */
export const FIXED_ROLES = Object.freeze({
  triumvirate: Object.freeze(['builder', 'reviewer', 'optimizer']),
  magi: Object.freeze(['scientist', 'protector', 'intuitive']),
});
export const FIXED_ROLE_WORDS = Object.freeze({
  builder: { label: 'Builder', help: 'Writes the answer to meet the contract, fixes what the review finds, and delivers it' },
  reviewer: { label: 'Reviewer', help: 'Writes the contract, then judges the work against it (findings only, never rewrites)' },
  optimizer: { label: 'Optimizer', help: 'Fresh eyes after the review: finds remaining errors and makes it clearer' },
  scientist: { label: 'Scientist', help: 'Judges by evidence and logic' },
  protector: { label: 'Protector', help: 'Judges by safety and care for the people affected' },
  intuitive: { label: 'Intuitive', help: 'Judges by practical sense and what the person truly wants' },
});

/** What the chair does in each style that has one. */
export const CHAIR_WORDS = Object.freeze({
  merge: 'The chair combines the seats’ answers into the reply.',
  debate: 'The chair combines the improved answers into the reply.',
  route: 'The chair picks the seat that answers each question.',
  magi: 'The chair proposes the reply the judges vote on, and writes the final answer.',
});

/** The options of a style (oracle/council.py OPTIONS and BOOL_OPTIONS). */
export const OPTIONS = Object.freeze({
  debate: [{ key: 'rounds', label: 'Rounds', help: 'How many times the seats read each other’s answers and improve their own.', min: 1, max: 3, def: 1 }],
  triumvirate: [
    { key: 'fixRounds', label: 'Fix rounds', help: 'How many times the Builder may fix what the review finds before the open issues go to you.', min: 1, max: 3, def: 2 },
    { key: 'deltaRounds', label: 'Change reviews', help: 'How many times the Reviewer checks the Optimizer’s changes before they are set aside.', min: 1, max: 3, def: 2 },
  ],
  magi: [{ key: 'amend', label: 'Amend once when denied', help: 'A reply the judges deny is amended once and voted on again.', bool: true, def: true }],
});

export const LENGTH_WORDS = Object.freeze({
  short: { label: 'Short', help: 'Quickest' },
  normal: { label: 'Normal', help: '' },
  long: { label: 'Long', help: 'For big questions' },
});

export const STAKES_WORDS = Object.freeze({
  routine: 'Routine',
  consequential: 'Consequential',
  critical: 'Critical',
});

export const TIER_WORDS = Object.freeze({
  0: { label: 'Tier 0', help: 'Only informs' },
  1: { label: 'Tier 1', help: 'Changes you can undo' },
  2: { label: 'Tier 2', help: 'Hard to undo' },
});

/** What each kind of turn is called on its own (the council's list of work). */
export const KIND_WORDS = Object.freeze({
  draft: 'Answer',
  critique: 'Critique',
  revision: 'Improved answer',
  route: 'Choice of seat',
  contract: 'Contract',
  build: 'Build',
  review: 'Review',
  fix: 'Fixes',
  'spot-check': 'Spot check',
  optimize: 'Debug and optimize',
  'delta-review': 'Review of the changes',
  proposal: 'Proposed reply',
  vote: 'Vote',
  amend: 'Amended reply',
});

const str = (v) => (typeof v === 'string' ? v : '');
const isObj = (v) => !!v && typeof v === 'object' && !Array.isArray(v);

// ---------------------------------------------------------------------------------------------
// The style of a chat
// ---------------------------------------------------------------------------------------------

/** Does this PC's Oracle have the council (Status.features)? */
export function councilSupported(status = state.status) {
  const f = status?.features;
  return Array.isArray(f) && f.includes('council');
}

/** Is the Council button shown: the PC has it and the setting "council" isn't off? */
export function councilShown(status = state.status, settings = state.settings) {
  return councilSupported(status) && settings?.council !== false;
}

export const isStyle = (value) => STYLES.includes(value);

/** The label and the help line of a style. */
export function styleWords(style) {
  return WORDS[isStyle(style) ? style : 'off'];
}

const isDraft = (chat) => !chat || !!chat._draft;

/** The style new chats start with (the setting councilDefault). */
export function defaultStyle(settings = state.settings) {
  return isStyle(settings?.councilDefault) ? settings.councilDefault : 'off';
}

/** The style of the open chat (or of the chat about to be made). */
export function chatStyle(chat = state.chat, draft = state.draftCouncil, settings = state.settings) {
  if (isDraft(chat)) return isStyle(draft) ? draft : defaultStyle(settings);
  return isStyle(chat.council) ? chat.council : 'off';
}

/** The field for the body of send, regenerate and a queued message: {council} or {} (not shown). */
export function councilBody(style = chatStyle()) {
  return councilShown() && isStyle(style) ? { council: style } : {};
}

export function resetDraftCouncil() {
  if (state.draftCouncil) set({ draftCouncil: null });
}

/** The chat's style was changed by a send or regenerate: show it at once (the PC stores it too). */
export function adoptStyle(chat, style) {
  if (!chat || isDraft(chat) || !isStyle(style)) return;
  if (style === 'off') delete chat.council;
  else chat.council = style;
  notify('chat');
}

/**
 * Choose the style of the open chat (or of the chat about to be made). Changed at once and put
 * back when the PC refuses; onError(message) shows why. Returns true when it was kept.
 */
export async function setStyle(style, { onError } = {}) {
  if (!isStyle(style)) return false;
  const chat = state.chat;
  if (isDraft(chat)) {
    set({ draftCouncil: style === defaultStyle() ? null : style });
    return true;
  }
  const prev = chat.council;
  adoptStyle(chat, style);
  try {
    const fresh = await api.patch(`/api/chats/${encodeURIComponent(chat.id)}`, { council: style });
    if (state.chat === chat && fresh) {
      if (isStyle(fresh.council) && fresh.council !== 'off') chat.council = fresh.council;
      else delete chat.council;
      notify('chat');
    }
    return true;
  } catch (err) {
    if (state.chat === chat) {
      if (prev === undefined) delete chat.council;
      else chat.council = prev;
      notify('chat');
    }
    onError?.(err.message);
    return false;
  }
}

// ---------------------------------------------------------------------------------------------
// Lineups (Settings → Council)
// ---------------------------------------------------------------------------------------------

/** A style's lineup as the settings hold it ({seats: [], ...}); an empty one when there is none. */
export function lineupOf(settings, style) {
  const all = settings?.councilLineups;
  const lineup = isObj(all) && isObj(all[style]) ? all[style] : {};
  return { ...lineup, seats: Array.isArray(lineup.seats) ? lineup.seats.filter(isObj) : [] };
}

/** The label of a seat's role (any style). */
export function roleLabel(role) {
  return (ROLES[role] || FIXED_ROLE_WORDS[role] || ROLES.analyst).label;
}

/** The help line of a seat's role (any style). */
export function roleHelp(role) {
  return (ROLES[role] || FIXED_ROLE_WORDS[role] || ROLES.analyst).help;
}

/** Can a seat be added to (or removed from) this lineup? */
export const canAddSeat = (style, lineup) => FLEX_STYLES.includes(style) && lineup.seats.length < MAX_SEATS;
export const canRemoveSeat = (style, lineup) => FLEX_STYLES.includes(style) && lineup.seats.length > MIN_SEATS;

let seatSeq = 0;
/** A new id for a seat ([A-Za-z0-9_-], unique in the lineup). */
export function newSeatId(style, lineup) {
  const taken = new Set(lineup.seats.map((s) => s.id));
  let id;
  do {
    id = `${style}-${Date.now().toString(36)}${(++seatSeq).toString(36)}`;
  } while (taken.has(id));
  return id;
}

/** "Analyst", or "Analyst 2" when that name is taken. */
export function freeName(base, lineup, except = null) {
  const names = new Set(lineup.seats.filter((s) => s !== except).map((s) => str(s.name).trim().toLowerCase()));
  if (!names.has(base.toLowerCase())) return base;
  for (let n = 2; ; n++) if (!names.has(`${base} ${n}`.toLowerCase())) return `${base} ${n}`;
}

/**
 * The lineup with one more seat: the first role nobody has yet (else Analyst), named after it, on
 * the chat's model. The lineup is not changed.
 */
export function addSeat(style, lineup) {
  if (!canAddSeat(style, lineup)) return lineup;
  const used = new Set(lineup.seats.map((s) => s.role));
  const role = ROLE_KEYS.filter((r) => r !== 'custom').find((r) => !used.has(r)) || 'analyst';
  const seat = { id: newSeatId(style, lineup), name: freeName(ROLES[role].label, lineup), role, model: '', instructions: '' };
  return { ...lineup, seats: [...lineup.seats, seat] };
}

/** The lineup without the seat with this id (never fewer than one). */
export function removeSeat(style, lineup, id) {
  if (!canRemoveSeat(style, lineup)) return lineup;
  return { ...lineup, seats: lineup.seats.filter((s) => s.id !== id) };
}

/**
 * The lineup with one seat changed. A seat still called after its old role is renamed after its
 * new one (an "Analyst" made a Skeptic becomes "Skeptic").
 */
export function updateSeat(lineup, id, patch) {
  return {
    ...lineup,
    seats: lineup.seats.map((s) => {
      if (s.id !== id) return s;
      const next = { ...s, ...patch };
      if (patch.role && patch.role !== s.role && ROLES[s.role] && ROLES[patch.role]
          && str(s.name).trim().replace(/\s+\d+$/, '').toLowerCase() === ROLES[s.role].label.toLowerCase()) {
        next.name = freeName(ROLES[patch.role].label, lineup, s);
      }
      return next;
    }),
  };
}

/** A seat that can't be saved yet, and why ('' when it can). */
export function seatProblem(seat) {
  if (seat.role === 'custom' && !str(seat.instructions).trim()) return T.customNeedsWords;
  return '';
}

/** The settings' lineups with one style's lineup replaced. */
export function withLineup(settings, style, lineup) {
  const all = isObj(settings?.councilLineups) ? settings.councilLineups : {};
  return { ...all, [style]: lineup };
}

/**
 * The Triumvirate's seats that share a model with another of its seats ("" is the chat's model, so
 * seats left on it share it): their names, in seat order. Mirrors Setup.same_model on the PC.
 */
export function sameModelSeats(lineup) {
  const by = new Map();
  for (const s of lineup.seats) {
    const key = str(s.model).trim();
    by.set(key, [...(by.get(key) || []), s]);
  }
  return lineup.seats.filter((s) => by.get(str(s.model).trim()).length > 1).map((s) => str(s.name).trim() || roleLabel(s.role));
}

/** The warning for a Triumvirate whose roles share models, or ''. */
export function sameModelNote(lineup) {
  const names = sameModelSeats(lineup);
  if (names.length < 2) return '';
  if (names.length === lineup.seats.length) return T.sameModelAll;
  return T.sameModel(joinNames(names));
}

/** "A", "A and B", "A, B and C". */
export function joinNames(names) {
  if (names.length <= 1) return names.join('');
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

/**
 * The choices of a model dropdown: the chat's model first, then the models a seat can use
 * (Model.id, Model.name; not one llama.cpp can't open, Model.usable false). A model the seat
 * names that it can't use is kept as a choice, marked.
 */
export function modelChoices(models, current = '') {
  const list = Array.isArray(models) ? models.filter((m) => isObj(m) && str(m.id)) : [];
  const cur = str(current).trim();
  const out = [{ value: '', label: T.chatModel, help: T.chatModelHelp }];
  for (const m of list) {
    if (m.usable === false && m.id !== cur) continue;
    const label = str(m.name) || m.id;
    out.push(m.usable === false ? { value: m.id, label: `${label} (${T.cantUse})`, missing: true } : { value: m.id, label });
  }
  if (cur && !list.some((m) => m.id === cur)) out.push({ value: cur, label: `${cur} (${T.notInstalled})`, missing: true });
  return out;
}

/**
 * Why a seat (or the chair) can't use the model it names, or '' when it can: it isn't on this
 * computer any more, or llama.cpp can't open it. As the PC sees it (oracle/app.py _model_names).
 */
export function seatModelProblem(models, id) {
  const cur = str(id).trim();
  if (!cur || !Array.isArray(models)) return '';
  const m = models.find((x) => isObj(x) && x.id === cur);
  if (!m) return T.seatModelGone;
  return m.usable === false ? T.seatModelBroken : '';
}

/** The name of a seat's model for a line of text. */
export function modelName(models, id) {
  const cur = str(id).trim();
  if (!cur) return T.chatModel;
  const m = Array.isArray(models) ? models.find((x) => isObj(x) && x.id === cur) : null;
  return m ? str(m.name) || m.id : cur;
}

/** "3 seats: Analyst, Creative and Skeptic." for the menu of the message box. */
export function lineupLine(settings, style) {
  if (!STORED_STYLES.includes(style)) return '';
  const seats = lineupOf(settings, style).seats;
  if (!seats.length) return '';
  const names = joinNames(seats.map((s) => str(s.name).trim() || roleLabel(s.role)));
  return `${seats.length === 1 ? '1 seat' : `${seats.length} seats`}: ${names}.`;
}

/** The value of a style's option, within its range. */
export function optionValue(lineup, option) {
  const v = lineup?.[option.key];
  if (option.bool) return typeof v === 'boolean' ? v : option.def;
  return Number.isInteger(v) ? Math.min(option.max, Math.max(option.min, v)) : option.def;
}

// ---------------------------------------------------------------------------------------------
// The council of a reply (Message.council, "council" and "councilText" events)
// ---------------------------------------------------------------------------------------------

/** A message's council record, or null (anything malformed counts as none). */
export function recordOf(m) {
  const r = m?.council;
  return isObj(r) && Array.isArray(r.turns) && STORED_STYLES.includes(r.style) ? r : null;
}

/** The turns of a record that can be shown, in order. */
export function turnsOf(record) {
  return Array.isArray(record?.turns) ? record.turns.filter((t) => isObj(t) && str(t.id) && str(t.kind)) : [];
}

/**
 * Add a "councilText" event's text to its turn. `at` is where in the turn's text it starts, in
 * characters as Python counts them (code points: an emoji is one, not two): text the page has
 * already (a snapshot sent meanwhile) is not added twice; a gap (an event missed) waits for the
 * next whole record. Returns true when the text changed.
 */
export function applyCouncilText(record, ev) {
  if (!record || !isObj(ev) || typeof ev.add !== 'string' || !Number.isInteger(ev.at) || ev.at < 0) return false;
  const turn = turnsOf(record).find((t) => t.id === ev.turnId);
  if (!turn) return false;
  const text = str(turn.text);
  const chars = Array.from(text);
  if (ev.at > chars.length) return false;
  const next = (ev.at === chars.length ? text : chars.slice(0, ev.at).join('')) + ev.add;
  if (next.length <= text.length && text.startsWith(next)) return false;
  turn.text = next;
  if (ev.add) delete turn.thinking;
  return true;
}

/** The seat of a turn (n 0 is the chair) as the record has it. */
export function seatOf(record, n) {
  if (n === 0) {
    const chair = isObj(record?.chair) ? record.chair : {};
    return { n: 0, name: 'The chair', role: 'chair', roleLabel: 'Chair', modelId: str(chair.modelId), modelName: str(chair.modelName) };
  }
  const seats = Array.isArray(record?.seats) ? record.seats : [];
  return seats.find((s) => isObj(s) && s.n === n) || null;
}

/** The title of a turn: its step's title (the PC's words), else the seat's name and the kind of work. */
export function turnTitle(m, turn, record = recordOf(m)) {
  const step = Array.isArray(m?.steps) ? m.steps.find((s) => isObj(s) && s.id === turn.id) : null;
  if (step && str(step.title).trim()) return step.title.trim();
  const seat = seatOf(record, turn.seat);
  const who = str(seat?.name) || 'The council';
  return `${who}: ${KIND_WORDS[turn.kind] || 'Work'}`;
}

const ACTIVE = new Set(['waiting', 'running']);
export const turnActive = (turn) => ACTIVE.has(turn?.status);

/** Is the council still at work on this reply (its seats, before the final answer)? */
export function councilLive(m, record = recordOf(m)) {
  return !!record && !!m?.pending && record.phase === 'seats';
}

/** The turn being written now (the first running one, else the first waiting one), or null. */
export function activeTurn(record) {
  const turns = turnsOf(record);
  return turns.find((t) => t.status === 'running') || turns.find((t) => t.status === 'waiting') || null;
}

/**
 * The council's part of a finished reply's summary, as the PC writes it (oracle/tools/prompt.py
 * council_phrase): the Magi's count, the Triumvirate's outcome, "Chose Analyst" or "Council of 3".
 */
export function councilPhrase(steps) {
  const council = (Array.isArray(steps) ? steps : []).filter((s) => isObj(s) && s.kind === 'council');
  if (!council.length) return '';
  for (const stage of ['tally', 'summary', 'route']) {
    const found = council.filter((s) => s.stage === stage && s.status === 'done' && typeof s.title === 'string');
    if (found.length) {
      const title = found[found.length - 1].title;
      return stage === 'tally' ? `Magi: ${title.slice(0, 1).toLowerCase()}${title.slice(1)}` : title;
    }
  }
  const seats = new Set(council.filter((s) => s.status === 'done' && Number.isInteger(s.seat) && s.seat > 0).map((s) => s.seat));
  if (!seats.size) return '';
  return seats.size === 1 ? 'Council of 1' : `Council of ${seats.size}`;
}

/** A finished reply's summary without the council's part (the council has a row of its own). */
export function withoutCouncil(summary, steps) {
  const text = str(summary);
  const phrase = councilPhrase(steps);
  if (!phrase) return text;
  if (text === phrase) return '';
  return text.startsWith(`${phrase} · `) ? text.slice(phrase.length + 3) : text;
}

/** The steps of the work row: everything but the council's (its own row shows those). */
export function nonCouncilSteps(steps) {
  return (Array.isArray(steps) ? steps : []).filter((s) => !(isObj(s) && s.kind === 'council'));
}

/**
 * What the council's row says: {text, live}. While the seats work, the turn being written ("Analyst
 * is answering…"); afterwards the PC's phrase ("Council of 3", "Magi: approved, 2 of 3").
 */
export function councilLabel(m, record = recordOf(m)) {
  if (!record) return { text: '', live: false };
  if (councilLive(m, record)) {
    const turn = activeTurn(record);
    if (turn) {
      const title = turnTitle(m, turn, record);
      return { text: /[….]$/.test(title) ? title : `${title}…`, live: true };
    }
    return { text: `${styleWords(record.style).label} council at work…`, live: true };
  }
  const phrase = councilPhrase(m?.steps);
  if (phrase) return { text: phrase, live: false };
  const done = new Set(turnsOf(record).filter((t) => t.status === 'done' && t.seat > 0).map((t) => t.seat));
  if (done.size) return { text: done.size === 1 ? 'Council of 1' : `Council of ${done.size}`, live: false };
  return { text: `${styleWords(record.style).label} council`, live: false };
}

/** The Magi's votes as tiles: the latest round's vote of each judge, in seat order. */
export function magiTiles(record) {
  if (record?.style !== 'magi') return [];
  const seats = (Array.isArray(record.seats) ? record.seats : []).filter(isObj);
  const votes = turnsOf(record).filter((t) => t.kind === 'vote');
  const round = Math.max(0, ...votes.map((t) => (Number.isInteger(t.round) ? t.round : 1)));
  return seats.map((seat) => {
    const turn = votes.filter((t) => t.seat === seat.n && (t.round || 1) === round).pop()
      || votes.filter((t) => t.seat === seat.n).pop() || null;
    const vote = turn && turn.status === 'done' && (turn.vote === 'approve' || turn.vote === 'deny') ? turn.vote : '';
    return {
      seat,
      turn,
      vote,
      stakes: turn && STAKES_WORDS[turn.stakes] ? turn.stakes : '',
      status: turn ? str(turn.status) : (seat.problem ? 'skipped' : 'waiting'),
    };
  });
}

/** The Magi's result in words: {title, detail, result} ('' title while nothing was counted). */
export function magiResult(record) {
  const magi = isObj(record?.magi) ? record.magi : null;
  if (!magi || !['approved', 'denied', 'none'].includes(magi.result)) return { title: '', detail: '', result: str(magi?.result) };
  if (magi.result === 'none') return { title: 'No clear vote', detail: 'The judges’ votes couldn’t be read, so the reply was written without them.', result: 'none' };
  const of = Number.isInteger(magi.of) ? magi.of : 3;
  const approvals = Number.isInteger(magi.approvals) ? magi.approvals : 0;
  const required = Number.isInteger(magi.required) ? magi.required : (magi.stakes === 'critical' ? of : Math.floor(of / 2) + 1);
  const stakes = STAKES_WORDS[magi.stakes] || STAKES_WORDS.routine;
  const amended = Number.isInteger(magi.round) && magi.round > 1;
  const title = magi.result === 'approved'
    ? `Approved${amended ? ' on the amended reply' : ''}, ${approvals} of ${of}`
    : `Denied, ${approvals} of ${of} approved`;
  const need = required >= of ? `all ${of} must approve` : `${required} of ${of} must approve`;
  return { title, detail: `${stakes} stakes: ${need}.`, result: magi.result };
}

/** The Triumvirate's outcome in words: {title, tier, open, questions}. */
export function triView(record, m = null) {
  const tri = isObj(record?.tri) ? record.tri : null;
  if (record?.style !== 'triumvirate' || !tri) return null;
  const summary = Array.isArray(m?.steps)
    ? m.steps.filter((s) => isObj(s) && s.kind === 'council' && s.stage === 'summary' && typeof s.title === 'string').pop()
    : null;
  let title = str(summary?.title);
  if (!title) {
    if (tri.state === 'working') title = '';
    else if (tri.state === 'unseated') title = 'The Triumvirate couldn’t sit';
    else if (tri.state === 'no-answer') title = 'The Builder couldn’t build an answer';
    else if (tri.state === 'stopped') title = 'Stopped';
    else title = 'Triumvirate';
  }
  const list = (v) => (Array.isArray(v) ? v.filter((x) => typeof x === 'string' && x.trim()).slice(0, 8) : []);
  const tier = Number.isInteger(tri.tier) && TIER_WORDS[tri.tier] ? tri.tier : 0;
  return { title, tier, tierWords: TIER_WORDS[tier], open: list(tri.open), questions: list(tri.questions), optimized: !!tri.optimized, setAside: !!tri.setAside, state: str(tri.state) };
}

// The headings seats write in the turns that have a form (oracle/council.py CONTRACT_HEADS and
// the others), by kind of turn.
const REVIEW_HEADS = ['FINDINGS', 'COVERAGE', 'VERDICT'];
const HEADS = Object.freeze({
  contract: ['GOAL', 'CHECKS', 'OUT OF SCOPE', 'QUESTIONS', 'SIDE-EFFECT TIER'],
  build: ['ANSWER', 'ASSUMPTIONS', 'CONTRACT CONCERNS'],
  review: REVIEW_HEADS,
  'spot-check': REVIEW_HEADS,
  'delta-review': REVIEW_HEADS,
  fix: ['RESOLUTIONS', 'REVISED ANSWER'],
  optimize: ['DEBUG LOG', 'IMPROVEMENTS', 'REVISED ANSWER'],
  vote: ['REASONS', 'CONDITIONS', 'STAKES', 'VOTE'],
});
const SEVERITY = /^([ \t]*(?:[-*+][ \t]+|\d+[.)][ \t]+)?)\[(BLOCKER|MAJOR|MINOR)\][ \t]*/gim;
const sentence = (w) => w.slice(0, 1).toUpperCase() + w.slice(1).toLowerCase();
const HEAD_RES = new Map(Object.entries(HEADS).map(([kind, heads]) => [kind, new RegExp(
  // "GOAL: …", "**Goal:** …", "### CHECKS:" (a line of its own, or with its words after it)
  `^[ \\t]*(?:#{1,6}[ \\t]+)?[*_]{0,2}(${heads.join('|')})[*_]{0,2}[ \\t]*:[*_]{0,2}[ \\t]*(.*)$`, 'gim')]));

/**
 * A turn's text for reading: the headings of a form in bold and in sentence case ("Out of scope"),
 * each one a paragraph of its own, a review's [MAJOR] tags as words, and a one-word answer such as
 * "STAKES: CRITICAL" in sentence case. What the seat wrote is otherwise left as it is (Copy gives
 * it as written).
 */
export function turnMarkdown(text, kind) {
  const re = HEAD_RES.get(kind);
  if (typeof text !== 'string' || !re) return str(text);
  let out = text.replace(re, (_, head, rest) => {
    const word = sentence(head);
    const value = rest.trim();
    if (!value) return `\n**${word}**\n`;
    return `\n**${word}:** ${/^[A-Z]{2,}$/.test(value) ? sentence(value) : value}\n`;
  });
  if (REVIEW_HEADS === HEADS[kind]) out = out.replace(SEVERITY, (_, lead, sev) => `${lead}**${sentence(sev)}:** `);
  return out.replace(/^\n+/, '').replace(/\n{3,}/g, '\n\n');
}

/** The line under a turn: its model, how much it wrote and how long it took. */
export function turnMeta(record, turn) {
  const seat = seatOf(record, turn.seat);
  const bits = [];
  const model = str(seat?.modelName) || str(seat?.modelId);
  if (model) bits.push(model);
  if (Number.isInteger(turn.tokens) && turn.tokens > 0) bits.push(turn.tokens === 1 ? '1 token' : `${turn.tokens.toLocaleString('en-US')} tokens`);
  if (Number.isInteger(turn.ms) && turn.ms > 0) bits.push(turn.ms < 1000 ? 'under 1 s' : `${Math.round(turn.ms / 1000)} s`);
  return bits.join(' · ');
}
