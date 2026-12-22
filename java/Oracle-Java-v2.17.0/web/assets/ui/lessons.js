// Settings → Learning (Oracle 2.7): the lessons Oracle learned from how its replies were rated,
// what changed (with Undo), "Review now", and how each model's replies were rated. The words and
// the cleaning of the PC's answer are in ui/lessonsstate.js; the API is docs/API.md, "Lessons".
import { api } from '../api.js';
import { h, icon, timeAgo } from './dom.js';
import { state } from './store.js';
import { confirmDialog, promptDialog } from './overlay.js';
import { toast } from './toasts.js';
import { T, MODES, lessonsOf, sortedLessons, lessonTag, historyOf, reviewLine, reportOf } from './lessonsstate.js';

const MAX_TEXT = 240;

export function lessonsPage(ctx, { row, group, pageHead, selectControl, saveSettings }) {
  const body = h('div', { 'aria-live': 'polite' }, h('p', { class: 'row-desc' }, 'Loading…'));
  const reviewBtn = h('button', { type: 'button', class: 'btn btn-secondary btn-sm', 'data-lessons-review': '' }, icon('refresh', 14), T.reviewNow);
  const reviewText = h('div', { class: 'row-desc lessons-review-line' }, '');
  const addBtn = h('button', { type: 'button', class: 'btn btn-secondary btn-sm', 'data-lessons-add': '' }, icon('plus', 14), T.add);
  const modeNote = h('p', { class: 'group-note' }, '');
  let answer = null;
  let seq = 0;

  let inReview = false;
  const mode = () => state.settings?.selfImprove || 'ask';
  const paintMode = () => {
    modeSelect.setValue(mode());
    paintReview();
    modeNote.textContent = mode() === 'off' ? T.offNote : mode() === 'ask' ? T.askNote : '';
    modeNote.hidden = !modeNote.textContent;
  };
  const modeSelect = selectControl(MODES, mode(), (v) => { saveSettings({ selfImprove: v }).then(paintMode).catch(() => modeSelect.setValue(mode())); }, T.modeLabel);

  async function load() {
    const mine = ++seq;
    try {
      const got = await api.get('/api/lessons');
      if (mine !== seq) return;
      answer = got;
      draw();
    } catch (err) {
      if (mine !== seq) return;
      answer = null;
      paintReview();
      body.replaceChildren(h('p', { class: 'row-desc', role: 'alert' }, err.message));
    }
  }

  async function act(fn, done) {
    try {
      const out = await fn();
      if (done) toast(done);
      await load();
      return out;
    } catch (err) {
      toast(err.message, { kind: 'error' });
      return null;
    }
  }

  const patch = (lesson, change, done) => act(() => api.patch(`/api/lessons/${encodeURIComponent(lesson.id)}`, change), done);

  async function edit(lesson) {
    const text = await promptDialog({ title: T.editTitle, label: T.addLabel, value: lesson.text, maxLength: MAX_TEXT });
    if (text != null && text.trim() && text.trim() !== lesson.text) patch(lesson, { text: text.trim() }, 'Lesson saved');
  }

  async function remove(lesson) {
    const ok = lesson.status === 'proposed' || await confirmDialog({ title: T.deleteTitle, message: T.deleteMessage, confirm: 'Delete', danger: true });
    if (ok) act(() => api.del(`/api/lessons/${encodeURIComponent(lesson.id)}`), lesson.status === 'proposed' ? 'Suggestion turned down' : 'Lesson deleted');
  }

  async function add() {
    const text = await promptDialog({ title: T.addTitle, label: T.addLabel, placeholder: T.addPlaceholder, confirm: 'Add', maxLength: MAX_TEXT });
    if (text != null && text.trim()) act(() => api.post('/api/lessons', { text: text.trim() }), 'Lesson added');
  }
  addBtn.addEventListener('click', add);

  reviewBtn.addEventListener('click', async () => {
    if (inReview || mode() === 'off') return;
    inReview = true;
    paintReview();
    try {
      // Oracle Java returns the completed review in the POST response.
      answer = await api.post('/api/lessons/review', {});
      seq++;
      draw();
    } catch (err) {
      toast(err.message, { kind: 'error' });
    } finally {
      inReview = false;
      paintReview();
    }
  });

  function paintReview(reviewing = inReview || state.status?.lessons?.reviewing === true) {
    reviewBtn.disabled = reviewing || !answer || mode() === 'off';
    modeSelect.disabled = reviewing;
    reviewText.textContent = reviewing ? T.reviewing : (answer ? reviewLine(answer, (t) => timeAgo(t)) : '');
  }

  function button(label, onClick, cls = 'btn btn-ghost btn-sm') {
    const b = h('button', { type: 'button', class: cls }, label);
    b.addEventListener('click', onClick);
    return b;
  }

  function lessonRow(lesson) {
    const actions = h('div', { class: 'lessons-actions' });
    if (lesson.status === 'proposed') {
      actions.append(button('Keep', () => patch(lesson, { status: 'on' }, 'Lesson kept'), 'btn btn-secondary btn-sm'), button('Turn down', () => remove(lesson)));
    } else {
      actions.append(
        button(lesson.status === 'off' ? 'Resume' : 'Pause', () => patch(lesson, { status: lesson.status === 'off' ? 'on' : 'off' })),
        button('Edit', () => edit(lesson)),
        button('Delete', () => remove(lesson)));
    }
    const from = lesson.from.length ? `From “${lesson.from.map((f) => f.title).join('”, “')}”` : '';
    const desc = h('div', { class: 'row-desc' },
      h('div', { class: 'lessons-meta' }, [lessonTag(lesson), from, lesson.createdAt ? timeAgo(lesson.createdAt) : ''].filter(Boolean).join(' · ')));
    return row({ label: h('div', { class: `row-label lessons-text${lesson.status === 'off' ? ' is-paused' : ''}` }, lesson.text), desc, control: actions, cls: 'lessons-row wrap-control' });
  }

  function historyRow(entry) {
    const undo = entry.undoable ? button('Undo', () => act(() => api.post(`/api/lessons/changes/${encodeURIComponent(entry.id)}/undo`, {}), 'Undone')) : null;
    const meta = [entry.why, entry.from.length ? `From “${entry.from.join('”, “')}”` : '', entry.at ? timeAgo(entry.at) : ''].filter(Boolean).join(' · ');
    return row({
      label: h('div', { class: 'row-label' }, entry.verb, entry.text ? h('span', { class: 'mem-set-subject' }, ` · ${entry.text}`) : null),
      desc: meta ? h('div', { class: 'mem-set-from' }, meta) : null,
      control: undo,
    });
  }

  function draw() {
    const lessons = sortedLessons(lessonsOf(answer));
    const followed = lessons.filter((x) => x.status === 'on').length;
    const max = Number.isInteger(answer?.max) ? answer.max : 15;
    const rows = lessons.length ? lessons.map(lessonRow) : [row({ label: 'Nothing learned yet', desc: T.none })];
    const report = reportOf(answer);
    const history = historyOf(answer);
    body.replaceChildren(
      group('Lessons', rows, { action: addBtn, note: followed >= max ? T.full(max) : null }),
      group(T.reportLabel, report.models.length
        ? [...report.models.map((m) => row({ label: m.name, desc: m.line })),
          ...report.tips.map((tip) => row({ label: h('div', { class: 'row-label lessons-tip' }, icon('lightbulb', 14), h('span', {}, 'Tip')), desc: tip }))]
        : [row({ label: T.reportEmpty, desc: 'Each thumbs up or down counts here, per model.' })],
      { note: report.trend || null }),
      ...(history.length ? [group(T.historyLabel, history.map(historyRow))] : []));
    paintReview();
  }

  let version = state.status?.lessons?.version;
  let reviewing = state.status?.lessons?.reviewing;
  ctx.watch('status', () => {
    const l = state.status?.lessons || {};
    if (l.version === version && l.reviewing === reviewing) return;
    version = l.version;
    reviewing = l.reviewing;
    paintReview();
    load();
  });
  ctx.watch('settings', paintMode);
  paintMode();
  load();

  return h('div', {}, pageHead(T.title),
    h('p', { class: 'page-intro' }, T.intro),
    group('Learning', [
      row({ label: T.modeLabel, desc: T.modeDesc, control: modeSelect }),
      row({ label: 'Look back at rated replies', desc: reviewText, control: reviewBtn }),
    ], { note: modeNote }),
    body);
}
