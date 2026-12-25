// Unit tests for oracle/web/assets/ui/ownstate.js: the sidebar's search inside chats and the
// words of reminders (Oracle 2.6).
//   node --test tests/web/*.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  ownSupported, searchable, searchPlan, whenText, remindersOf, unseenOf, noticeText, reminderLine, remindersMark,
  MAX_NOTICES, runningPrograms, waitingChats, waitingText,
} from '../../oracle/web/assets/ui/ownstate.js';
import { summaryText, activeLabel, stepIcon, asksOnStep, CODE_ANSWERS, FOLDER_ANSWERS, FOLDER_WAITING } from '../../oracle/web/assets/ui/steps.js';
import { actionsFor } from '../../oracle/web/assets/ui/msgstate.js';

const chats = [
  { id: 'a1', title: 'Roof insulation' },
  { id: 'b2', title: 'Holiday plans' },
  { id: 'c3', title: 'Untitled' },
];
const title = (c) => c.title;

test('ownSupported: only a PC that lists "ownTools"', () => {
  assert.equal(ownSupported({ features: ['tools', 'ownTools'] }), true);
  assert.equal(ownSupported({ features: ['tools'] }), false);
  assert.equal(ownSupported(null), false);
});

test('searchable: at least two characters', () => {
  assert.equal(searchable(' a '), false);
  assert.equal(searchable('ab'), true);
  assert.equal(searchable(undefined), false);
});

test('searchPlan: no query lists every chat', () => {
  assert.deepEqual(searchPlan(chats, '  ', title, null), { named: chats, inText: [] });
});

test('searchPlan: names first, then chats found by their text, without doubles', () => {
  const found = { q: 'roof', hits: [
    { chatId: 'a1', snippet: 'the roof needs 20 cm', inTitle: false }, // (its name matches already)
    { chatId: 'b2', snippet: '…a hut with a green roof…', inTitle: false },
    { chatId: 'b2', snippet: 'second hit of the same chat' },
    { chatId: 'zz', snippet: 'a chat this list does not show' },
    { chatId: 'c3', snippet: 'Untitled', inTitle: true },
  ] };
  const plan = searchPlan(chats, 'Roof', title, found);
  // (c3: the PC found it by its name, which this page's own look at the names did not)
  assert.deepEqual(plan.named.map((c) => c.id), ['a1', 'c3']);
  assert.deepEqual(plan.inText, [{ chat: chats[1], snippet: '…a hut with a green roof…' }]);
});

test('searchPlan: a chat the PC found by its name, the words in another order, is listed', () => {
  const list = [{ id: 'r1', title: 'Repair of the roof' }, { id: 'h1', title: 'Holiday' }];
  const found = { q: 'roof repair', hits: [{ chatId: 'r1', snippet: 'Call the roofer', inTitle: true }] };
  const plan = searchPlan(list, 'roof repair', title, found);
  assert.deepEqual(plan.named.map((c) => c.id), ['r1']);
  assert.deepEqual(plan.inText, []);
});

test('searchPlan: hits of an earlier query are not shown', () => {
  const plan = searchPlan(chats, 'holiday', title, { q: 'roof', hits: [{ chatId: 'c3', snippet: 'x' }] });
  assert.deepEqual(plan.named.map((c) => c.id), ['b2']);
  assert.deepEqual(plan.inText, []);
});

test('whenText: today, tomorrow, yesterday, another day, another year', () => {
  const now = new Date(2026, 11, 10, 21, 23);
  assert.equal(whenText(new Date(2026, 11, 10, 23, 5).toISOString(), now), 'Today, 11:05 PM');
  assert.equal(whenText(new Date(2026, 11, 11, 9, 0).toISOString(), now), 'Tomorrow, 9:00 AM');
  assert.equal(whenText(new Date(2026, 11, 9, 0, 30).toISOString(), now), 'Yesterday, 12:30 AM');
  assert.equal(whenText(new Date(2026, 11, 24, 12, 0).toISOString(), now), 'Thu 24 Dec, 12:00 PM');
  assert.equal(whenText(new Date(2027, 0, 2, 8, 15).toISOString(), now), 'Sat 2 Jan 2027, 8:15 AM');
  assert.equal(whenText('soon', now), '');
});

test('remindersOf and unseenOf: only what can be shown, the oldest unseen first', () => {
  const data = {
    waiting: [{ id: 'w1', message: 'Call the dentist', at: '2026-12-11T17:00:00Z' }, { id: '', message: 'x' }, null],
    shown: [
      { id: 's3', message: 'Newest', seen: false },
      { id: 's2', message: 'Closed', seen: true },
      { id: 's1', message: 'Oldest' },
      { id: 's0', message: '   ' },
    ],
  };
  assert.deepEqual(remindersOf(data).waiting.map((r) => r.id), ['w1']);
  assert.deepEqual(remindersOf(data).shown.map((r) => r.id), ['s3', 's2', 's1']);
  assert.deepEqual(unseenOf(data).map((r) => r.id), ['s1', 's3']);
  assert.deepEqual(remindersOf(null), { waiting: [], shown: [] });
});

test('noticeText and reminderLine', () => {
  assert.equal(noticeText({ message: ' Call the dentist ' }), 'Reminder: Call the dentist');
  const now = new Date(2026, 11, 10, 21, 23);
  const at = new Date(2026, 11, 11, 9, 0).toISOString();
  assert.equal(reminderLine({ at, chatTitle: 'Errands' }, now), 'Tomorrow, 9:00 AM · From “Errands”');
  assert.equal(reminderLine({ at }, now), 'Tomorrow, 9:00 AM');
  assert.match(noticeText({ message: 'Bins', late: true, at: new Date().toISOString() }), /^Reminder: Bins \(it was due today, /);
  // A day's name keeps its capital ("Tue", "Thu" begin with the same letters as "Today")...
  const lastWeek = new Date(Date.now() - 7 * 86_400_000);
  assert.match(noticeText({ message: 'Bins', late: true, at: lastWeek.toISOString() }),
    /^Reminder: Bins \(it was due (Sun|Mon|Tue|Wed|Thu|Fri|Sat) \d/);
  // ... and a time that can't be read leaves no empty bracket.
  assert.equal(noticeText({ message: 'Bins', late: true, at: 'soon' }), 'Reminder: Bins');
});

test('remindersMark: the version and the count of unseen reminders both count', () => {
  const mark = (version, unseen) => remindersMark({ reminders: { version, unseen } });
  // The PC was restarted: its version is the number this window saw last, but a reminder that
  // came due while it was off waits to be shown.
  assert.notEqual(mark(2, 0), mark(2, 1));
  assert.notEqual(mark(2, 1), mark(3, 1));
  assert.equal(mark(2, 1), mark(2, 1));
  assert.equal(remindersMark(null), '|');
  assert.equal(remindersMark({ reminders: { version: 'x' } }), '|');
  assert.equal(MAX_NOTICES, 3);
});

test('steps: the new kinds have icons, phrases and their own question', () => {
  assert.equal(stepIcon('chats'), 'chat');
  assert.equal(stepIcon('code'), 'terminal');
  assert.equal(stepIcon('reminder'), 'clock');
  const done = (id, tool, kind) => ({ id, tool, kind, status: 'done' });
  assert.equal(summaryText([done('s1', 'search_chats', 'chats'), done('s2', 'run_python', 'code'), done('s3', 'set_reminder', 'reminder'),
    done('s4', 'recall', 'memory'), done('s5', 'cancel_reminder', 'reminder'), done('s6', 'list_reminders', 'reminder')]),
  'Searched earlier chats · Looked in memory · Ran a program · Set a reminder · Cancelled a reminder');
  assert.equal(asksOnStep({ kind: 'code' }), true);
  assert.equal(asksOnStep({ kind: 'folder' }), true);
  assert.equal(asksOnStep({ kind: 'screen' }), false);
  assert.equal(activeLabel({ id: 's1', kind: 'code', status: 'waiting' }), FOLDER_WAITING);
  // A program is asked about every time: there is no "allow all" among its answers.
  assert.deepEqual(CODE_ANSWERS.map((a) => a.answer), ['allow', 'deny']);
  assert.ok(FOLDER_ANSWERS.some((a) => a.answer === 'allow-all'));
});

test('a reminder is not a reply: no retry and no thumbs, but it can be copied and deleted', () => {
  const chat = { id: 'a1', messages: [] };
  const reminder = { id: 'm2', role: 'assistant', content: '**Reminder:** call the dentist', reminder: 'abcdefabcdef' };
  const acts = actionsFor(chat, reminder, { newest: true });
  assert.equal(acts.retry, false);
  assert.equal(acts.react, false);
  assert.equal(acts.copy, true);
  const reply = actionsFor(chat, { id: 'm1', role: 'assistant', content: 'Hello' }, { newest: true });
  assert.equal(reply.retry, true);
  assert.equal(reply.react, true);
});

test('only programs that run now are listed, and a damaged answer lists none', () => {
  const p = { id: 'p2', command: 'python -m http.server', folder: '/tmp', started: 1, running: true };
  assert.deepEqual(runningPrograms({ programs: [p, { ...p, id: 'p1', running: false }, { id: 3 }, null] }), [p]);
  for (const bad of [null, {}, { programs: 'x' }]) assert.deepEqual(runningPrograms(bad), []);
});

test('waitingChats: the chats that need an answer, but not the one that shows its question already', () => {
  const list = [{ id: 'a1', asking: true }, { id: 'b2', generating: true }, { id: 'c3', asking: true }, { id: 'd4', asking: 'yes' }, null];
  const ids = (options) => waitingChats(list, options).map((c) => c.id);
  assert.deepEqual(ids(), ['a1', 'c3']);
  assert.deepEqual(ids({ open: 'a1' }), ['c3']);
  assert.deepEqual(ids({ open: 'a1', screen: 'c3' }), []);
  assert.deepEqual(waitingChats(undefined), []);
  assert.equal(waitingText(['Sums']), '“Sums” needs your answer: it waits until you allow or refuse its next step.');
  assert.match(waitingText(['Sums', 'Roof']), /^2 chats need your answer/);
});
