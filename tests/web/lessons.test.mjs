// Lessons (Oracle 2.7): what Settings → Learning says about them (ui/lessonsstate.js).
// Run with: node --test tests/web/

import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  lessonsSupported, lessonsOf, sortedLessons, lessonTag, historyOf, reviewLine, ratedText, reportOf, MODES,
} from '../../oracle/web/assets/ui/lessonsstate.js';

const CHAT = '0123456789abcdef';

test('which Oracle learns lessons', () => {
  assert.equal(lessonsSupported({ features: ['memory', 'lessons'] }), true);
  assert.equal(lessonsSupported({ features: ['memory'] }), false);
  assert.equal(lessonsSupported(null), false);
  assert.deepEqual(MODES.map((m) => m.value), ['auto', 'ask', 'off']);
});

test('lessons are cleaned and sorted: suggested, followed, paused', () => {
  const answer = { lessons: [
    { id: 'aa11', text: ' Keep it short. ', status: 'on', by: 'oracle', createdAt: '2026-12-10T10:00:00Z', from: [{ id: CHAT, title: 'Formats' }, { id: '../x', title: 'bad' }] },
    { id: 'bb22', text: 'Use metric units.', status: 'off', by: 'you', createdAt: '2026-12-11T10:00:00Z' },
    { id: 'cc33', text: 'Show whole files.', status: 'proposed', by: 'oracle', createdAt: '2026-12-09T10:00:00Z' },
    { id: 'dd44', text: 'Newer rule.', status: 'on', by: 'oracle', createdAt: '2026-12-11T09:00:00Z' },
    { id: 'NOT-HEX', text: 'x', status: 'on' }, { id: 'ee55', text: '', status: 'on' }, { id: 'ff66', text: 'y', status: 'maybe' }, null,
  ] };
  const lessons = lessonsOf(answer);
  assert.equal(lessons.length, 4);
  assert.deepEqual(lessons[0], { id: 'aa11', text: 'Keep it short.', status: 'on', by: 'oracle', createdAt: '2026-12-10T10:00:00Z', from: [{ id: CHAT, title: 'Formats' }] });
  assert.deepEqual(sortedLessons(lessons).map((x) => x.id), ['cc33', 'dd44', 'aa11', 'bb22']);
  assert.deepEqual(lessons.map(lessonTag), ['Learned from your feedback', 'Paused', 'Suggested', 'Learned from your feedback']);
  assert.equal(lessonTag({ status: 'on', by: 'you' }), 'Written by you');
  assert.deepEqual(lessonsOf({}), []);
});

test('what changed, in plain words', () => {
  const answer = { history: [
    { id: 'a1', action: 'learned', text: 'Keep it short.', why: 'From thumbs down', from: [{ id: CHAT, title: 'Formats' }], at: '2026-12-11T01:00:00Z', undoable: true },
    { id: 'a2', action: 'mystery', text: 'x' },
    { id: 'a3', action: 'undone', text: 'Old rule.', why: 'Undid “dropped”', undoable: false },
  ] };
  assert.deepEqual(historyOf(answer), [
    { id: 'a1', verb: 'Learned', text: 'Keep it short.', why: 'From thumbs down', from: ['Formats'], at: '2026-12-11T01:00:00Z', undoable: true },
    { id: 'a3', verb: 'Undone', text: 'Old rule.', why: 'Undid “dropped”', from: [], at: '', undoable: false },
  ]);
  assert.equal(reviewLine({ lastReview: { at: 'T', summary: 'Looked at 4 rated replies: nothing new to learn.' } }, () => '2 hours ago'),
    'Last review 2 hours ago: Looked at 4 rated replies: nothing new to learn.');
  assert.equal(reviewLine({ lastReview: {} }), '');
});

test('the report card', () => {
  assert.equal(ratedText(8, 2), '8 of 10 thumbs up');
  assert.equal(ratedText(0, 0), '');
  const out = reportOf({ report: {
    models: [{ name: 'Qwen', up: 8, down: 2, retried: 1, corrected: 2 }, { name: 'Gemma', up: 0, down: 0, retried: 3 }, { up: 1 }],
    tips: ['For code, Qwen got 8 of 9 thumbs up, and Gemma got 1 of 5.', 7],
    trend: { before: { up: 3, rated: 6 }, since: { up: 8, rated: 10 } },
  } });
  assert.deepEqual(out.models, [{ name: 'Qwen', line: '8 of 10 thumbs up · 1 retry · 2 corrections' }, { name: 'Gemma', line: '3 retries' }]);
  assert.deepEqual(out.tips, ['For code, Qwen got 8 of 9 thumbs up, and Gemma got 1 of 5.']);
  assert.equal(out.trend, 'Since Oracle began learning lessons, 80% of rated replies got a thumbs up (before: 50%).');
  assert.equal(reportOf({ report: { trend: { before: { up: 1, rated: 2 }, since: { up: 3, rated: 3 } } } }).trend, '');
  assert.deepEqual(reportOf(null), { models: [], tips: [], trend: '' });
});
