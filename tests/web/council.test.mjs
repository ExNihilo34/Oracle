// Unit tests for oracle/web/assets/ui/council.js (Oracle 2.3: the Council button's words, the style
// of the open chat, the lineups of Settings → Council and the council of a reply).
//   node --test tests/web/
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  STYLES, STORED_STYLES, FLEX_STYLES, FIXED_STYLES, CHAIR_STYLES, MAX_SEATS, T, ROLES, FIXED_ROLES, OPTIONS,
  councilSupported, councilShown, isStyle, styleWords, defaultStyle, chatStyle, councilBody, resetDraftCouncil,
  adoptStyle, setStyle, lineupOf, roleLabel, roleHelp, canAddSeat, canRemoveSeat, freeName, addSeat, removeSeat,
  updateSeat, seatProblem, withLineup, sameModelSeats, sameModelNote, joinNames, modelChoices, seatModelProblem,
  modelName, lineupLine,
  optionValue, recordOf, turnsOf, applyCouncilText, seatOf, turnTitle, turnActive, councilLive, activeTurn,
  councilPhrase, withoutCouncil, nonCouncilSteps, councilLabel, magiTiles, magiResult, triView, turnMeta,
  turnMarkdown,
} from '../../oracle/web/assets/ui/council.js';
import { state, set, on } from '../../oracle/web/assets/ui/store.js';

const withCouncil = { features: ['tools', 'projects', 'effort', 'council'] };

function fakeFetch(handler) {
  const calls = [];
  const prev = globalThis.fetch;
  globalThis.fetch = async (path, opts) => {
    calls.push({ path, method: opts.method, body: opts.body ? JSON.parse(opts.body) : null });
    const [status, data] = handler(path, opts);
    return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
  };
  return { calls, restore: () => { globalThis.fetch = prev; } };
}

/** Three seats as oracle/council.py default_lineup("merge") has them. */
const mergeLineup = () => ({
  seats: [
    { id: 'merge-1', name: 'Analyst', role: 'analyst', model: '', instructions: '' },
    { id: 'merge-2', name: 'Creative', role: 'creative', model: '', instructions: '' },
    { id: 'merge-3', name: 'Skeptic', role: 'skeptic', model: '', instructions: '' },
  ],
  chair: '',
});

// ---------------------------------------------------------------------------------------------
// The style of a chat
// ---------------------------------------------------------------------------------------------

test('the styles and their words mirror the PC', () => {
  assert.deepEqual([...STYLES], ['off', 'merge', 'review', 'debate', 'route', 'triumvirate', 'magi']);
  assert.deepEqual([...STORED_STYLES], STYLES.slice(1));
  assert.deepEqual([...FLEX_STYLES], ['merge', 'review', 'debate', 'route']);
  assert.deepEqual([...FIXED_STYLES], ['triumvirate', 'magi']);
  assert.deepEqual([...CHAIR_STYLES], ['merge', 'debate', 'route', 'magi']);
  for (const style of STYLES) {
    const w = styleWords(style);
    assert.ok(w.label && w.help && w.short, style);
    // (the menu's line must fit one row of a 320 px menu)
    assert.ok(w.short.length <= 42, `${style}: "${w.short}" is too long for the menu`);
  }
  assert.equal(styleWords('magi').label, 'Magi');
  assert.equal(styleWords('triumvirate').label, 'Triumvirate');
  assert.equal(styleWords('nonsense').label, 'Off');
  assert.equal(isStyle('debate'), true);
  assert.equal(isStyle('Debate'), false);
  assert.equal(isStyle(undefined), false);
  assert.equal(T.title, 'Council');
});

test('the button is only offered when the PC has the council and the setting is on', () => {
  assert.equal(councilSupported(withCouncil), true);
  assert.equal(councilSupported({ features: ['tools', 'effort'] }), false); // an older PC
  assert.equal(councilSupported({ features: 'council' }), false);
  assert.equal(councilSupported(null), false);
  assert.equal(councilShown(withCouncil, { council: true }), true);
  assert.equal(councilShown(withCouncil, {}), true); // (not in the settings yet: on)
  assert.equal(councilShown(withCouncil, { council: false }), false);
  assert.equal(councilShown({ features: [] }, { council: true }), false);
});

test('the style of the open chat, and of the chat about to be made', () => {
  assert.equal(defaultStyle({ councilDefault: 'debate' }), 'debate');
  assert.equal(defaultStyle({ councilDefault: 'bogus' }), 'off');
  assert.equal(defaultStyle(null), 'off');
  // The new-chat screen: the draft choice, else the setting councilDefault.
  assert.equal(chatStyle(null, null, { councilDefault: 'magi' }), 'magi');
  assert.equal(chatStyle(null, 'review', { councilDefault: 'magi' }), 'review');
  assert.equal(chatStyle({ _draft: true }, 'off', { councilDefault: 'magi' }), 'off');
  assert.equal(chatStyle(null, 'bogus', {}), 'off');
  // A made chat: its own style (none is Off), never the draft's or the default.
  assert.equal(chatStyle({ id: 'c1' }, 'review', { councilDefault: 'magi' }), 'off');
  assert.equal(chatStyle({ id: 'c1', council: 'route' }, null, {}), 'route');
  assert.equal(chatStyle({ id: 'c1', council: 'bogus' }, null, {}), 'off');
});

test('send, regenerate and a queued message carry the style only when the button is shown', () => {
  set({ status: withCouncil, settings: { council: true } });
  assert.deepEqual(councilBody('debate'), { council: 'debate' });
  assert.deepEqual(councilBody('off'), { council: 'off' });
  assert.deepEqual(councilBody('bogus'), {});
  set({ settings: { council: false } });
  assert.deepEqual(councilBody('debate'), {});
  set({ status: { features: ['tools'] }, settings: { council: true } });
  assert.deepEqual(councilBody('debate'), {}); // an older PC doesn't know the field
});

test('adopting a style from a send changes the open chat at once', () => {
  const chat = { id: 'c1', council: 'merge' };
  adoptStyle(chat, 'magi');
  assert.equal(chat.council, 'magi');
  adoptStyle(chat, 'off');
  assert.equal('council' in chat, false);
  adoptStyle(chat, 'bogus');
  assert.equal('council' in chat, false);
  const draft = { _draft: true };
  adoptStyle(draft, 'review');
  assert.equal('council' in draft, false);
});

test('choosing a style on the new-chat screen keeps it until the chat is made', async () => {
  set({ status: withCouncil, settings: { council: true, councilDefault: 'merge' }, chat: null, draftCouncil: null });
  let calls = 0;
  const off = on('draftCouncil', () => { calls++; });
  try {
    assert.equal(await setStyle('magi'), true);
    assert.equal(state.draftCouncil, 'magi');
    assert.equal(chatStyle(), 'magi');
    assert.equal(await setStyle('merge'), true); // the default itself: nothing kept
    assert.equal(state.draftCouncil, null);
    assert.equal(chatStyle(), 'merge');
    assert.equal(await setStyle('off'), true);
    assert.equal(state.draftCouncil, 'off');
    assert.equal(await setStyle('bogus'), false);
    resetDraftCouncil();
    assert.equal(state.draftCouncil, null);
    assert.equal(calls, 4);
  } finally {
    off();
  }
});

test('choosing a style of a made chat saves it on the PC', async () => {
  const chat = { id: 'c 1', council: 'merge' };
  set({ chat });
  const f = fakeFetch(() => [200, { id: 'c 1', council: 'debate' }]);
  try {
    assert.equal(await setStyle('debate'), true);
    assert.deepEqual(f.calls, [{ path: '/api/chats/c%201', method: 'PATCH', body: { council: 'debate' } }]);
    assert.equal(chat.council, 'debate');
  } finally {
    f.restore();
  }
  // Off: the PC's chat has no field any more.
  const g = fakeFetch(() => [200, { id: 'c 1' }]);
  try {
    assert.equal(await setStyle('off'), true);
    assert.equal('council' in chat, false);
  } finally {
    g.restore();
  }
});

test('a style the PC refuses goes back, with its sentence', async () => {
  const chat = { id: 'c2', council: 'route' };
  set({ chat });
  const f = fakeFetch(() => [400, { error: '“council” must be one of: off, merge, review, debate, route, triumvirate, magi.' }]);
  let said = '';
  try {
    const pending = setStyle('magi', { onError: (m) => { said = m; } });
    assert.equal(chat.council, 'magi'); // shown at once
    assert.equal(await pending, false);
    assert.equal(chat.council, 'route'); // and put back
    assert.match(said, /must be one of/);
  } finally {
    f.restore();
  }
  // A chat that had no style gets none back.
  const bare = { id: 'c3' };
  set({ chat: bare });
  const g = fakeFetch(() => [500, {}]);
  try {
    assert.equal(await setStyle('review'), false);
    assert.equal('council' in bare, false);
  } finally {
    g.restore();
  }
});

// ---------------------------------------------------------------------------------------------
// Lineups (Settings → Council)
// ---------------------------------------------------------------------------------------------

test('a lineup from the settings, and an empty one when it is missing or malformed', () => {
  const settings = { councilLineups: { merge: mergeLineup(), review: { seats: 'x' } } };
  assert.equal(lineupOf(settings, 'merge').seats.length, 3);
  assert.equal(lineupOf(settings, 'merge').chair, '');
  assert.deepEqual(lineupOf(settings, 'review').seats, []);
  assert.deepEqual(lineupOf(settings, 'magi'), { seats: [] });
  assert.deepEqual(lineupOf(null, 'merge'), { seats: [] });
  assert.deepEqual(lineupOf({ councilLineups: { merge: { seats: [null, 3, { id: 'a' }] } } }, 'merge').seats, [{ id: 'a' }]);
  // The settings are not changed by the copy.
  const copy = lineupOf(settings, 'merge');
  copy.seats.push({ id: 'new' });
  assert.equal(settings.councilLineups.merge.seats.length, 3);
});

test('roles have words; the fixed styles have three roles each', () => {
  assert.equal(roleLabel('skeptic'), 'Skeptic');
  assert.equal(roleLabel('builder'), 'Builder');
  assert.equal(roleLabel('protector'), 'Protector');
  assert.equal(roleLabel('nonsense'), 'Analyst');
  assert.match(roleHelp('reviewer'), /contract/);
  assert.deepEqual([...FIXED_ROLES.triumvirate], ['builder', 'reviewer', 'optimizer']);
  assert.deepEqual([...FIXED_ROLES.magi], ['scientist', 'protector', 'intuitive']);
  assert.equal(ROLES.custom.label, 'Custom');
});

test('seats can be added up to eight and removed down to one, only in the flexible styles', () => {
  let lineup = mergeLineup();
  assert.equal(canAddSeat('merge', lineup), true);
  assert.equal(canAddSeat('magi', lineup), false);
  assert.equal(canRemoveSeat('triumvirate', lineup), false);
  // The first role nobody has yet, named after it, on the chat's model.
  lineup = addSeat('merge', lineup);
  const added = lineup.seats[3];
  assert.equal(added.role, 'expert');
  assert.equal(added.name, 'Expert');
  assert.equal(added.model, '');
  assert.match(added.id, /^[A-Za-z0-9_-]{1,40}$/);
  lineup = addSeat('merge', lineup);
  assert.equal(lineup.seats[4].role, 'teacher');
  // Every role taken: another Analyst, with a free name.
  lineup = addSeat('merge', lineup);
  assert.equal(lineup.seats[5].role, 'analyst');
  assert.equal(lineup.seats[5].name, 'Analyst 2');
  lineup = addSeat('merge', addSeat('merge', lineup));
  assert.equal(lineup.seats.length, MAX_SEATS);
  assert.equal(new Set(lineup.seats.map((s) => s.id)).size, MAX_SEATS);
  assert.equal(canAddSeat('merge', lineup), false);
  assert.equal(addSeat('merge', lineup), lineup); // (no ninth seat)
  // Removing: never below one.
  let small = removeSeat('merge', mergeLineup(), 'merge-2');
  assert.deepEqual(small.seats.map((s) => s.id), ['merge-1', 'merge-3']);
  small = removeSeat('merge', small, 'merge-1');
  assert.equal(canRemoveSeat('merge', small), false);
  assert.equal(removeSeat('merge', small, 'merge-3'), small);
  // Fixed styles never change their number of seats.
  const tri = { seats: [{ id: 'b', role: 'builder' }, { id: 'r', role: 'reviewer' }, { id: 'o', role: 'optimizer' }] };
  assert.equal(addSeat('triumvirate', tri), tri);
  assert.equal(removeSeat('triumvirate', tri, 'b'), tri);
});

test('free names, and a seat renamed after its new role', () => {
  const lineup = mergeLineup();
  assert.equal(freeName('Teacher', lineup), 'Teacher');
  assert.equal(freeName('Analyst', lineup), 'Analyst 2');
  assert.equal(freeName('analyst', lineup), 'Analyst 2'.replace('Analyst', 'analyst'));
  // An "Analyst" made a Teacher becomes "Teacher".
  let next = updateSeat(lineup, 'merge-1', { role: 'teacher' });
  assert.equal(next.seats[0].name, 'Teacher');
  assert.equal(next.seats[0].role, 'teacher');
  assert.equal(lineup.seats[0].name, 'Analyst'); // (the lineup itself is not changed)
  // Made a Skeptic while another Skeptic sits: a free name.
  next = updateSeat(lineup, 'merge-1', { role: 'skeptic' });
  assert.equal(next.seats[0].name, 'Skeptic 2');
  // A seat with a name of its own keeps it.
  const named = updateSeat(lineup, 'merge-2', { name: 'Bob' });
  assert.equal(updateSeat(named, 'merge-2', { role: 'expert' }).seats[1].name, 'Bob');
  // "Analyst 2" counts as named after its role too.
  const two = { seats: [...lineup.seats, { id: 'x', name: 'Analyst 2', role: 'analyst', model: '' }] };
  assert.equal(updateSeat(two, 'x', { role: 'expert' }).seats[3].name, 'Expert');
  // Other fields change as given.
  assert.equal(updateSeat(lineup, 'merge-3', { model: 'qwen' }).seats[2].model, 'qwen');
  assert.equal(updateSeat(lineup, 'nope', { model: 'qwen' }).seats.every((s) => s.model === ''), true);
});

test('a custom role needs its own words before it can be saved', () => {
  assert.equal(seatProblem({ role: 'custom', instructions: '' }), T.customNeedsWords);
  assert.equal(seatProblem({ role: 'custom', instructions: '   ' }), T.customNeedsWords);
  assert.equal(seatProblem({ role: 'custom', instructions: 'Answer as a careful family doctor.' }), '');
  assert.equal(seatProblem({ role: 'analyst' }), '');
});

test('one style’s lineup replaced in the settings', () => {
  const settings = { councilLineups: { merge: mergeLineup(), magi: { seats: [] } } };
  const next = withLineup(settings, 'merge', { seats: [] });
  assert.deepEqual(next.merge, { seats: [] });
  assert.equal(next.magi, settings.councilLineups.magi);
  assert.equal(settings.councilLineups.merge.seats.length, 3);
  assert.deepEqual(withLineup({}, 'route', { seats: [] }), { route: { seats: [] } });
});

test('the Triumvirate warns when its roles share a model', () => {
  const tri = (b, r, o) => ({ seats: [
    { id: 'b', name: 'Builder', role: 'builder', model: b },
    { id: 'r', name: 'Reviewer', role: 'reviewer', model: r },
    { id: 'o', name: 'Optimizer', role: 'optimizer', model: o },
  ] });
  assert.deepEqual(sameModelSeats(tri('a', 'b', 'c')), []);
  assert.equal(sameModelNote(tri('a', 'b', 'c')), '');
  assert.deepEqual(sameModelSeats(tri('a', 'a', 'c')), ['Builder', 'Reviewer']);
  assert.equal(sameModelNote(tri('a', 'a', 'c')), T.sameModel('Builder and Reviewer'));
  // "" is the chat's model: seats left on it share it.
  assert.deepEqual(sameModelSeats(tri('', 'b', '')), ['Builder', 'Optimizer']);
  assert.equal(sameModelNote(tri('', '', '')), T.sameModelAll);
  assert.equal(joinNames([]), '');
  assert.equal(joinNames(['A']), 'A');
  assert.equal(joinNames(['A', 'B']), 'A and B');
  assert.equal(joinNames(['A', 'B', 'C']), 'A, B and C');
});

test('a model dropdown: the chat’s model first, then the models a seat can use, a missing one marked', () => {
  const models = [{ id: 'gemma', name: 'Gemma 4 12B' }, { id: 'qwen', name: '' }, null, { name: 'no id' },
    { id: 'phi', name: 'Phi 5 Mini', usable: false }];
  assert.deepEqual(modelChoices(models, ''), [
    { value: '', label: T.chatModel, help: T.chatModelHelp },
    { value: 'gemma', label: 'Gemma 4 12B' },
    { value: 'qwen', label: 'qwen' },
  ]);
  const withGone = modelChoices(models, 'llama-old');
  assert.equal(withGone.length, 4);
  assert.deepEqual(withGone[3], { value: 'llama-old', label: `llama-old (${T.notInstalled})`, missing: true });
  // A model llama.cpp can't open is only listed when the seat already names it.
  assert.deepEqual(modelChoices(models, 'phi').at(-1), { value: 'phi', label: `Phi 5 Mini (${T.cantUse})`, missing: true });
  assert.equal(modelChoices(null, '').length, 1);
  assert.equal(seatModelProblem(models, ''), '');
  assert.equal(seatModelProblem(models, 'gemma'), '');
  assert.equal(seatModelProblem(models, 'llama-old'), T.seatModelGone);
  assert.equal(seatModelProblem(models, 'phi'), T.seatModelBroken);
  assert.equal(seatModelProblem(null, 'llama-old'), ''); // (the list isn't known yet)
  assert.equal(modelName(models, ''), T.chatModel);
  assert.equal(modelName(models, 'gemma'), 'Gemma 4 12B');
  assert.equal(modelName(models, 'gone'), 'gone');
});

test('the menu’s line about the seats of a style', () => {
  const settings = { councilLineups: { merge: mergeLineup(), route: { seats: [{ id: 'x', name: '', role: 'teacher' }] } } };
  assert.equal(lineupLine(settings, 'merge'), '3 seats: Analyst, Creative and Skeptic.');
  assert.equal(lineupLine(settings, 'route'), '1 seat: Teacher.');
  assert.equal(lineupLine(settings, 'off'), '');
  assert.equal(lineupLine(settings, 'magi'), ''); // (no lineup in the settings yet)
  // While another machine's chats are shown, its seats answer: the words say which machine.
  assert.equal(T.elsewhere('Mac mini'), 'The chats shown here live on Mac mini, which answers with its own seats. Choose them in Oracle on Mac mini.');
});

test('a style’s options stay within their range', () => {
  const [rounds] = OPTIONS.debate;
  assert.equal(optionValue({}, rounds), 1);
  assert.equal(optionValue({ rounds: 3 }, rounds), 3);
  assert.equal(optionValue({ rounds: 9 }, rounds), 3);
  assert.equal(optionValue({ rounds: 0 }, rounds), 1);
  assert.equal(optionValue({ rounds: '2' }, rounds), 1);
  const [fix, delta] = OPTIONS.triumvirate;
  assert.equal(optionValue({}, fix), 2);
  assert.equal(optionValue({}, delta), 2);
  const [amend] = OPTIONS.magi;
  assert.equal(optionValue({}, amend), true);
  assert.equal(optionValue({ amend: false }, amend), false);
  assert.equal(optionValue({ amend: 'no' }, amend), true);
});

// ---------------------------------------------------------------------------------------------
// The council of a reply
// ---------------------------------------------------------------------------------------------

function mergeRecord() {
  return {
    style: 'merge',
    phase: 'seats',
    seats: [
      { n: 1, name: 'Analyst', role: 'analyst', roleLabel: 'Analyst', modelId: 'gemma', modelName: 'Gemma 4 12B' },
      { n: 2, name: 'Creative', role: 'creative', roleLabel: 'Creative', modelId: 'gemma', modelName: 'Gemma 4 12B' },
      { n: 3, name: 'Skeptic', role: 'skeptic', roleLabel: 'Skeptic', modelId: 'qwen', modelName: 'Qwen 3.6' },
    ],
    chair: { modelId: 'gemma', modelName: 'Gemma 4 12B' },
    turns: [
      { id: 'c1', kind: 'draft', seat: 1, status: 'done', text: 'Use the 3-2-1 rule.', tokens: 148, ms: 1300 },
      { id: 'c2', kind: 'draft', seat: 2, status: 'running', text: 'Think about' },
      { id: 'c3', kind: 'draft', seat: 3, status: 'waiting', text: '' },
    ],
  };
}

test('a reply’s record, or none when it is malformed', () => {
  assert.ok(recordOf({ council: mergeRecord() }));
  assert.equal(recordOf({}), null);
  assert.equal(recordOf({ council: { style: 'merge' } }), null);
  assert.equal(recordOf({ council: { style: 'off', turns: [] } }), null);
  assert.equal(recordOf({ council: { style: 'bogus', turns: [] } }), null);
  assert.equal(recordOf({ council: [1, 2] }), null);
  assert.deepEqual(turnsOf({ turns: [null, { id: 'x' }, { id: 'y', kind: 'draft' }, 'z'] }), [{ id: 'y', kind: 'draft' }]);
  assert.deepEqual(turnsOf(null), []);
});

test('text that streams into a turn: added once, overlaps skipped, gaps wait for the next record', () => {
  const record = mergeRecord();
  const turn = record.turns[1];
  assert.equal(applyCouncilText(record, { turnId: 'c2', at: 11, add: ' which photos' }), true);
  assert.equal(turn.text, 'Think about which photos');
  // The same piece again (a snapshot came first): nothing changes.
  assert.equal(applyCouncilText(record, { turnId: 'c2', at: 11, add: ' which photos' }), false);
  assert.equal(turn.text, 'Think about which photos');
  // A piece that overlaps the end: only what's new is added.
  assert.equal(applyCouncilText(record, { turnId: 'c2', at: 18, add: 'photos you' }), true);
  assert.equal(turn.text, 'Think about which photos you');
  // A gap (an event was missed): left for the next whole record.
  assert.equal(applyCouncilText(record, { turnId: 'c2', at: 99, add: 'later' }), false);
  // Places are counted as the PC counts them: an emoji is one character, not two.
  turn.text = 'Photos 📷 first';
  assert.equal(applyCouncilText(record, { turnId: 'c2', at: 14, add: ', then 🎥' }), true);
  assert.equal(turn.text, 'Photos 📷 first, then 🎥');
  assert.equal(applyCouncilText(record, { turnId: 'c2', at: 9, add: 'first, then 🎥' }), false);
  assert.equal(applyCouncilText(record, { turnId: 'c2', at: 8, add: ' second' }), true);
  assert.equal(turn.text, 'Photos 📷 second');
  turn.text = 'Think about which photos you';
  // Unknown turns and malformed events are ignored.
  assert.equal(applyCouncilText(record, { turnId: 'nope', at: 0, add: 'x' }), false);
  assert.equal(applyCouncilText(record, { turnId: 'c2', at: -1, add: 'x' }), false);
  assert.equal(applyCouncilText(record, { turnId: 'c2', at: 1.5, add: 'x' }), false);
  assert.equal(applyCouncilText(record, { turnId: 'c2', at: 0, add: 7 }), false);
  assert.equal(applyCouncilText(null, { turnId: 'c2', at: 0, add: 'x' }), false);
  // Text after thinking: the turn no longer thinks.
  const thinking = record.turns[2];
  thinking.thinking = true;
  assert.equal(applyCouncilText(record, { turnId: 'c3', at: 0, add: 'Sync' }), true);
  assert.equal('thinking' in thinking, false);
});

test('seats, titles and what is at work', () => {
  const record = mergeRecord();
  assert.equal(seatOf(record, 2).name, 'Creative');
  assert.deepEqual(seatOf(record, 0), { n: 0, name: 'The chair', role: 'chair', roleLabel: 'Chair', modelId: 'gemma', modelName: 'Gemma 4 12B' });
  assert.equal(seatOf(record, 9), null);
  const m = { id: 'm1', pending: true, council: record, steps: [{ id: 'c1', kind: 'council', title: 'Analyst answered', status: 'done', seat: 1 }] };
  assert.equal(turnTitle(m, record.turns[0]), 'Analyst answered'); // the PC's words
  assert.equal(turnTitle(m, record.turns[1]), 'Creative: Answer'); // (no step yet)
  assert.equal(turnTitle(m, { id: 'cx', kind: 'vote', seat: 9 }), 'The council: Vote');
  assert.equal(turnActive(record.turns[1]), true);
  assert.equal(turnActive(record.turns[2]), true);
  assert.equal(turnActive(record.turns[0]), false);
  assert.equal(councilLive(m), true);
  assert.equal(councilLive({ ...m, pending: false }), false);
  assert.equal(councilLive({ ...m, council: { ...record, phase: 'final' } }), false);
  assert.equal(activeTurn(record).id, 'c2');
  record.turns[1].status = 'done';
  assert.equal(activeTurn(record).id, 'c3');
  record.turns[2].status = 'done';
  assert.equal(activeTurn(record), null);
});

test('the council’s part of a reply’s summary, as the PC writes it', () => {
  const step = (s) => ({ kind: 'council', status: 'done', ...s });
  assert.equal(councilPhrase([]), '');
  assert.equal(councilPhrase([{ kind: 'web', status: 'done' }]), '');
  assert.equal(councilPhrase([step({ seat: 1 }), step({ seat: 2 }), step({ seat: 2 }), step({ seat: 0 })]), 'Council of 2');
  assert.equal(councilPhrase([step({ seat: 3 })]), 'Council of 1');
  assert.equal(councilPhrase([step({ seat: 1, status: 'error' })]), '');
  assert.equal(councilPhrase([step({ seat: 1 }), step({ stage: 'route', title: 'Chose Analyst' })]), 'Chose Analyst');
  assert.equal(councilPhrase([step({ stage: 'summary', title: 'Triumvirate: approved, optimized' })]), 'Triumvirate: approved, optimized');
  assert.equal(councilPhrase([step({ stage: 'tally', title: 'Denied, 1 of 3' }), step({ stage: 'tally', title: 'Approved on the amended reply, 3 of 3' })]),
    'Magi: approved on the amended reply, 3 of 3');
  const steps = [step({ seat: 1 }), step({ seat: 2 })];
  assert.equal(withoutCouncil('Council of 2 · Searched the web', steps), 'Searched the web');
  assert.equal(withoutCouncil('Council of 2', steps), '');
  assert.equal(withoutCouncil('Searched the web', []), 'Searched the web');
  assert.deepEqual(nonCouncilSteps([step({ seat: 1 }), { kind: 'web', id: 'w' }, null]), [{ kind: 'web', id: 'w' }, null]);
});

test('the row’s label: the turn at work while the seats work, the summary after', () => {
  const record = mergeRecord();
  const steps = [
    { id: 'c1', kind: 'council', title: 'Analyst answered', status: 'done', seat: 1 },
    { id: 'c2', kind: 'council', title: 'Creative is answering', status: 'running', seat: 2 },
  ];
  const m = { id: 'm1', pending: true, council: record, steps };
  assert.deepEqual(councilLabel(m), { text: 'Creative is answering…', live: true });
  steps[1].title = 'Creative answered';
  steps[1].status = 'done';
  record.turns[1].status = 'done';
  record.turns[2].status = 'done';
  steps.push({ id: 'c3', kind: 'council', title: 'Skeptic answered', status: 'done', seat: 3 });
  assert.deepEqual(councilLabel({ ...m, pending: false }), { text: 'Council of 3', live: false });
  // Nothing at work yet: the style.
  assert.deepEqual(councilLabel({ id: 'm2', pending: true, council: { style: 'debate', phase: 'seats', turns: [] } }),
    { text: 'Debate council at work…', live: true });
  assert.deepEqual(councilLabel({ id: 'm3' }), { text: '', live: false });
});

function magiRecord() {
  return {
    style: 'magi',
    phase: 'done',
    seats: [
      { n: 1, name: 'Melchior', role: 'scientist', roleLabel: 'Scientist', modelName: 'Gemma 4 12B' },
      { n: 2, name: 'Balthasar', role: 'protector', roleLabel: 'Protector', modelName: 'Gemma 4 12B' },
      { n: 3, name: 'Casper', role: 'intuitive', roleLabel: 'Intuitive', modelName: 'Qwen 3.6', problem: '' },
    ],
    turns: [
      { id: 'c1', kind: 'proposal', seat: 0, status: 'done', round: 1 },
      { id: 'c2', kind: 'vote', seat: 1, status: 'done', vote: 'approve', stakes: 'critical', round: 1 },
      { id: 'c3', kind: 'vote', seat: 2, status: 'done', vote: 'deny', stakes: 'critical', round: 1 },
      { id: 'c4', kind: 'vote', seat: 3, status: 'done', vote: 'approve', stakes: 'routine', round: 1 },
      { id: 'c5', kind: 'amend', seat: 0, status: 'done', round: 2 },
      { id: 'c6', kind: 'vote', seat: 1, status: 'done', vote: 'approve', stakes: 'critical', round: 2 },
      { id: 'c7', kind: 'vote', seat: 2, status: 'running', round: 2 },
    ],
    magi: { result: 'denied', approvals: 2, denials: 1, of: 3, stakes: 'critical', required: 3, round: 1 },
  };
}

test('the Magi’s tiles show each judge’s latest vote', () => {
  const tiles = magiTiles(magiRecord());
  assert.deepEqual(tiles.map((t) => [t.seat.name, t.vote, t.status, t.stakes]), [
    ['Melchior', 'approve', 'done', 'critical'],
    ['Balthasar', '', 'running', ''], // voting again on the amended reply
    ['Casper', 'approve', 'done', 'routine'], // (no second vote yet: the first one shows)
  ]);
  assert.deepEqual(magiTiles(mergeRecord()), []);
  const unseated = magiRecord();
  unseated.turns = [];
  unseated.seats[2].problem = 'The model isn’t on this computer any more.';
  assert.deepEqual(magiTiles(unseated).map((t) => t.status), ['waiting', 'waiting', 'skipped']);
});

test('the Magi’s result in words', () => {
  const record = magiRecord();
  assert.deepEqual(magiResult(record), { title: 'Denied, 2 of 3 approved', detail: 'Critical stakes: all 3 must approve.', result: 'denied' });
  record.magi = { result: 'approved', approvals: 3, of: 3, stakes: 'critical', required: 3, round: 2 };
  assert.equal(magiResult(record).title, 'Approved on the amended reply, 3 of 3');
  record.magi = { result: 'approved', approvals: 2, of: 3, stakes: 'consequential', required: 2, round: 1 };
  assert.deepEqual(magiResult(record), { title: 'Approved, 2 of 3', detail: 'Consequential stakes: 2 of 3 must approve.', result: 'approved' });
  record.magi = { result: 'none' };
  assert.equal(magiResult(record).title, 'No clear vote');
  record.magi = { result: 'counting' };
  assert.equal(magiResult(record).title, '');
  assert.equal(magiResult({}).title, '');
  // (an older record without "required": a majority, or all when critical)
  record.magi = { result: 'denied', approvals: 2, of: 3, stakes: 'critical' };
  assert.equal(magiResult(record).detail, 'Critical stakes: all 3 must approve.');
});

test('the Triumvirate’s outcome', () => {
  const record = {
    style: 'triumvirate', phase: 'done', seats: [], turns: [],
    tri: { tier: 2, open: ['Check 3 still fails.', '', 7], questions: ['How many photos?'], optimized: true, state: 'done' },
  };
  const steps = [{ id: 'summary1', kind: 'council', stage: 'summary', status: 'done', title: 'Triumvirate: open issues after 2 fix rounds' }];
  const view = triView(record, { steps });
  assert.equal(view.title, 'Triumvirate: open issues after 2 fix rounds');
  assert.equal(view.tier, 2);
  assert.equal(view.tierWords.help, 'Hard to undo');
  assert.deepEqual(view.open, ['Check 3 still fails.']);
  assert.deepEqual(view.questions, ['How many photos?']);
  assert.equal(view.optimized, true);
  assert.equal(triView({ ...record, tri: { ...record.tri, tier: 9 } }).tier, 0);
  assert.equal(triView({ ...record, tri: { state: 'unseated' } }).title, 'The Triumvirate couldn’t sit');
  assert.equal(triView({ ...record, tri: { state: 'working' } }).title, '');
  assert.equal(triView(mergeRecord()), null);
});

test('the line under a turn', () => {
  const record = mergeRecord();
  assert.equal(turnMeta(record, record.turns[0]), 'Gemma 4 12B · 148 tokens · 1 s');
  assert.equal(turnMeta(record, { seat: 3, tokens: 1, ms: 400 }), 'Qwen 3.6 · 1 token · under 1 s');
  assert.equal(turnMeta(record, { seat: 3, tokens: 12345 }), 'Qwen 3.6 · 12,345 tokens');
  assert.equal(turnMeta(record, { seat: 0 }), 'Gemma 4 12B');
  assert.equal(turnMeta(record, { seat: 9 }), '');
});

test('turns with a form read as headings, as written otherwise', () => {
  assert.equal(turnMarkdown('REASONS: Sound.\nCONDITIONS: None\nSTAKES: CRITICAL\nVOTE: DENY', 'vote'),
    '**Reasons:** Sound.\n\n**Conditions:** None\n\n**Stakes:** Critical\n\n**Vote:** Deny\n');
  assert.equal(turnMarkdown('GOAL: Back up photos.\nCHECKS:\n1. Three copies.\nSIDE-EFFECT TIER: 1', 'contract'),
    '**Goal:** Back up photos.\n\n**Checks**\n\n1. Three copies.\n\n**Side-effect tier:** 1\n');
  assert.equal(turnMarkdown('FINDINGS:\n[MAJOR] Check 3 fails.\n- [minor] Name it.\nVERDICT: 0 blockers, 1 major', 'review'),
    '**Findings**\n\n**Major:** Check 3 fails.\n- **Minor:** Name it.\n\n**Verdict:** 0 blockers, 1 major\n');
  // A heading the model put in bold or after #: the same.
  assert.equal(turnMarkdown('**ANSWER:**\nUse the rule.', 'build'), '**Answer**\n\nUse the rule.');
  assert.equal(turnMarkdown('## REVISED ANSWER:\nBetter.', 'fix'), '**Revised answer**\n\nBetter.');
  // A free answer is left as it is.
  assert.equal(turnMarkdown('Answer: yes\nVOTE: no', 'draft'), 'Answer: yes\nVOTE: no');
  assert.equal(turnMarkdown('', 'vote'), '');
  assert.equal(turnMarkdown(undefined, 'vote'), '');
});
