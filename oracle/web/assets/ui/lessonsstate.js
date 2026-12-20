// Lessons (Oracle 2.7): what Settings → Learning says about them. Pure, so the tests can read it
// (tests/web/lessons.test.mjs). The lessons themselves are the PC's (docs/API.md, "Lessons").

export const T = Object.freeze({
  title: 'Learning',
  intro: 'Oracle gets better at answering you over time. When your PC is quiet, it looks back at replies you rated with a thumbs up or down, asked again, or corrected, and writes short lessons for itself. Every reply then follows them, whichever model is loaded. Everything stays on your PC.',
  modeLabel: 'Learn from your feedback',
  modeDesc: 'What Oracle does with a lesson it works out.',
  none: 'No lessons yet. Rate replies with the thumbs up or down under them, and Oracle learns from that the next time your PC is quiet.',
  add: 'Add a lesson',
  addTitle: 'Add a lesson',
  addLabel: 'A rule for how Oracle should answer you',
  addPlaceholder: 'For example: Keep answers short unless I ask for detail.',
  editTitle: 'Edit lesson',
  reviewNow: 'Review now',
  reviewing: 'Reviewing replies…',
  historyLabel: 'What changed',
  reportLabel: 'How replies were rated',
  reportEmpty: 'No rated replies yet.',
  offNote: 'Oracle isn’t learning new lessons. The ones below are still followed; pause or delete any of them.',
  askNote: 'New lessons wait here until you keep them, and Oracle never drops a lesson you follow.',
  deleteTitle: 'Delete this lesson?',
  deleteMessage: 'Oracle stops following it. You can undo this under “What changed”.',
  full: (n) => `Oracle follows at most ${n} lessons.`,
});

export const MODES = Object.freeze([
  { value: 'auto', label: 'Learn by itself' },
  { value: 'ask', label: 'Suggest, I decide' },
  { value: 'off', label: 'Off' },
]);

const str = (v) => (typeof v === 'string' ? v : '');
const int = (v) => (Number.isInteger(v) && v >= 0 ? v : 0);
const ID = /^[0-9a-f]{1,24}$/;

/** Does this Oracle learn lessons (2.7)? */
export function lessonsSupported(status) {
  return Array.isArray(status?.features) && status.features.includes('lessons');
}

/** The lessons of an answer, cleaned: [{id, text, status, by, createdAt, from: [{id, title}]}]. */
export function lessonsOf(answer) {
  const list = Array.isArray(answer?.lessons) ? answer.lessons : [];
  return list.filter((x) => x && ID.test(str(x.id)) && str(x.text).trim() && ['on', 'off', 'proposed'].includes(x.status))
    .map((x) => ({
      id: x.id,
      text: str(x.text).trim(),
      status: x.status,
      by: x.by === 'you' ? 'you' : 'oracle',
      createdAt: str(x.createdAt),
      from: (Array.isArray(x.from) ? x.from : []).filter((f) => f && /^[0-9a-f]{16}$/.test(str(f.id)))
        .map((f) => ({ id: f.id, title: str(f.title).trim() || 'A chat' })),
    }));
}

/** The lessons in the order the page shows them: suggested ones first, then followed, then paused. */
export function sortedLessons(lessons) {
  const order = { proposed: 0, on: 1, off: 2 };
  return [...lessons].sort((a, b) => order[a.status] - order[b.status] || (a.createdAt < b.createdAt ? 1 : a.createdAt > b.createdAt ? -1 : 0));
}

/** "Learned from your feedback" / "Written by you" / "Suggested" / "Paused". */
export function lessonTag(lesson) {
  if (lesson.status === 'proposed') return 'Suggested';
  if (lesson.status === 'off') return 'Paused';
  return lesson.by === 'you' ? 'Written by you' : 'Learned from your feedback';
}

const VERBS = {
  learned: 'Learned', proposed: 'Suggested', dropped: 'Dropped', kept: 'Kept', 'turned down': 'Turned down',
  added: 'You added', edited: 'Edited', paused: 'Paused', resumed: 'Resumed', deleted: 'Deleted', undone: 'Undone',
};

/** The history as lines: [{id, verb, text, why, from, at, undoable}]; unknown actions are left out. */
export function historyOf(answer, limit = 20) {
  const list = Array.isArray(answer?.history) ? answer.history : [];
  const out = [];
  for (const c of list) {
    if (!c || typeof c !== 'object' || !VERBS[c.action] || !ID.test(str(c.id))) continue;
    const from = (Array.isArray(c.from) ? c.from : []).map((f) => str(f?.title).trim()).filter(Boolean);
    out.push({ id: c.id, verb: VERBS[c.action], text: str(c.text).trim(), why: str(c.why).trim(), from, at: str(c.at), undoable: c.undoable === true });
    if (out.length >= limit) break;
  }
  return out;
}

/** "Last review 2 hours ago: Looked at 4 rated replies and learned 1 lesson." ('' before the first). */
export function reviewLine(answer, ago = (t) => t) {
  const last = answer?.lastReview;
  if (!last || typeof last !== 'object' || !str(last.summary)) return '';
  return `${last.at ? `Last review ${ago(last.at)}: ` : ''}${str(last.summary)}`;
}

/** "8 of 10 thumbs up" for a {up, down} pair ('' with none). */
export function ratedText(up, down) {
  const n = int(up) + int(down);
  return n ? `${int(up)} of ${n} thumbs up` : '';
}

/**
 * The report card as rows: [{name, line}] with line like "8 of 10 thumbs up · 2 retries · 1
 * correction"; tips as given; trend as a sentence or ''.
 */
export function reportOf(answer) {
  const report = answer?.report && typeof answer.report === 'object' ? answer.report : {};
  const models = (Array.isArray(report.models) ? report.models : []).filter((m) => m && str(m.name)).map((m) => {
    const parts = [ratedText(m.up, m.down)];
    if (int(m.retried)) parts.push(`${int(m.retried)} ${int(m.retried) === 1 ? 'retry' : 'retries'}`);
    if (int(m.corrected)) parts.push(`${int(m.corrected)} ${int(m.corrected) === 1 ? 'correction' : 'corrections'}`);
    return { name: str(m.name), line: parts.filter(Boolean).join(' · ') || 'Not rated yet' };
  });
  const tips = (Array.isArray(report.tips) ? report.tips : []).map(str).filter(Boolean);
  let trend = '';
  const t = report.trend;
  if (t && typeof t === 'object' && int(t.since?.rated) >= 3 && int(t.before?.rated) >= 3) {
    const pctOf = (s) => Math.round((100 * int(s.up)) / int(s.rated));
    trend = `Since Oracle began learning lessons, ${pctOf(t.since)}% of rated replies got a thumbs up (before: ${pctOf(t.before)}%).`;
  }
  return { models, tips, trend };
}
