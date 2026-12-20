// Unit tests for the Oracle 3.0 look-and-usability modules that have no DOM:
//   ui/drafts.js (a draft per chat), ui/exportchat.js (a chat as Markdown), ui/appearance.js (text
//   size, chat width, long code lines) and ui/paletterank.js (how the quick jump orders matches).
//   node --test tests/web/
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  placeKey, loadDraft, saveDraft, clearDrafts, prune, DRAFTS_KEY, MAX_DRAFTS, MAX_DRAFT_CHARS, MAX_DRAFT_AGE_MS,
} from '../../oracle/web/assets/ui/drafts.js';
import { chatMarkdown, chatFileName } from '../../oracle/web/assets/ui/exportchat.js';
import { appearance, appearanceClasses, applyAppearance, setAppearance, TEXT_SIZES, CHAT_WIDTHS, CODE_WRAPS } from '../../oracle/web/assets/ui/appearance.js';
import { fold, scoreWord, scoreItem, rank } from '../../oracle/web/assets/ui/paletterank.js';

/** A stand-in for localStorage. */
function memoryStore(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (k) => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => { data.set(k, String(v)); },
    removeItem: (k) => { data.delete(k); },
    data,
  };
}

/** A stand-in for <html>'s classList. */
function fakeRoot() {
  const set = new Set();
  return {
    classList: {
      toggle: (c, on) => { if (on) set.add(c); else set.delete(c); },
      contains: (c) => set.has(c),
    },
    set,
  };
}

// ---- drafts ------------------------------------------------------------------------------------

test('placeKey: a chat, the new-chat screen, or no box at all', () => {
  assert.equal(placeKey({ name: 'chat', id: 'abc' }), 'chat:abc');
  assert.equal(placeKey({ name: 'new' }), 'new');
  assert.equal(placeKey({ name: 'projects' }), '');
  assert.equal(placeKey({ name: 'project', id: 'p1' }), '');
  assert.equal(placeKey({ name: 'chat' }), '');
  assert.equal(placeKey(null), '');
});

test('drafts: each place keeps its own words, and empty words forget them', () => {
  const store = memoryStore();
  const now = 1_000_000;
  saveDraft('chat:a', 'half a thought', { store, now });
  saveDraft('chat:b', 'another one', { store, now: now + 1 });
  saveDraft('new', 'for a new chat', { store, now: now + 2 });
  assert.equal(loadDraft('chat:a', { store, now }), 'half a thought');
  assert.equal(loadDraft('chat:b', { store, now }), 'another one');
  assert.equal(loadDraft('new', { store, now }), 'for a new chat');
  assert.equal(loadDraft('chat:none', { store, now }), '');
  assert.equal(loadDraft('', { store, now }), '');
  saveDraft('chat:a', '   \n ', { store, now });
  assert.equal(loadDraft('chat:a', { store, now }), '');
  assert.deepEqual(Object.keys(JSON.parse(store.getItem(DRAFTS_KEY))).sort(), ['chat:b', 'new']);
  // Nothing kept and nothing typed: the stored list isn't written at all.
  const before = store.getItem(DRAFTS_KEY);
  saveDraft('chat:zzz', '', { store, now });
  assert.equal(store.getItem(DRAFTS_KEY), before);
  clearDrafts({ store });
  assert.equal(store.getItem(DRAFTS_KEY), null);
  assert.equal(loadDraft('chat:b', { store, now }), '');
});

test('drafts: spaces and new lines inside the words are kept as typed', () => {
  const store = memoryStore();
  saveDraft('new', '  first line\n\n  second  ', { store, now: 1 });
  assert.equal(loadDraft('new', { store, now: 1 }), '  first line\n\n  second  ');
});

test('drafts: the oldest go first, old ones are forgotten, huge ones are cut', () => {
  const store = memoryStore();
  for (let i = 0; i < MAX_DRAFTS + 5; i++) saveDraft(`chat:${i}`, `words ${i}`, { store, now: 1000 + i });
  const kept = JSON.parse(store.getItem(DRAFTS_KEY));
  assert.equal(Object.keys(kept).length, MAX_DRAFTS);
  assert.equal(loadDraft('chat:0', { store, now: 2000 }), '');
  assert.equal(loadDraft(`chat:${MAX_DRAFTS + 4}`, { store, now: 2000 }), `words ${MAX_DRAFTS + 4}`);
  // A month later the draft reads as nothing, and the next save drops it.
  const later = 1000 + MAX_DRAFT_AGE_MS + 100;
  assert.equal(loadDraft(`chat:${MAX_DRAFTS + 4}`, { store, now: later }), '');
  saveDraft('chat:fresh', 'x', { store, now: later });
  assert.deepEqual(Object.keys(JSON.parse(store.getItem(DRAFTS_KEY))), ['chat:fresh']);
  saveDraft('chat:big', 'y'.repeat(MAX_DRAFT_CHARS + 50), { store, now: later });
  assert.equal(loadDraft('chat:big', { store, now: later }).length, MAX_DRAFT_CHARS);
});

test('drafts: a broken or missing store never throws', () => {
  const broken = memoryStore({ [DRAFTS_KEY]: '{not json' });
  assert.equal(loadDraft('new', { store: broken }), '');
  saveDraft('new', 'ok', { store: broken, now: 5 });
  assert.equal(loadDraft('new', { store: broken, now: 5 }), 'ok');
  const full = { getItem: () => null, setItem: () => { throw new Error('QuotaExceeded'); }, removeItem: () => {} };
  assert.doesNotThrow(() => saveDraft('new', 'words', { store: full }));
  assert.doesNotThrow(() => saveDraft('new', 'words', { store: null }));
  assert.equal(loadDraft('new', { store: null }), '');
  assert.deepEqual(prune({ a: { t: 'x', at: 'yesterday' }, b: null, c: { t: '', at: 1 } }, 2), {});
});

// ---- a chat as Markdown ------------------------------------------------------------------------

const CHAT = {
  id: 'c1',
  title: 'Plan a weekend in Lisbon',
  messages: [
    { id: 'u1', role: 'user', content: 'Where should I stay?', createdAt: '2026-12-20T17:00:00.000Z' },
    {
      id: 'a1', role: 'assistant', content: 'Try **Alfama** for the views [1].\n\n```bash\necho hi\n```\n', reasoning: 'secret thoughts',
      modelName: 'Gemma 4 12B', createdAt: '2026-12-20T17:00:05.000Z',
      sources: [
        { n: 1, kind: 'web', title: 'Lisbon [guide]', url: 'https://example.org/lisbon (old)', cited: true },
        { n: 2, kind: 'web', title: 'Not cited', url: 'https://example.org/x', cited: false },
        { n: 3, kind: 'file', title: 'notes.pdf', cited: true },
      ],
    },
    { id: 'u2', role: 'user', content: '', images: ['data:image/png;base64,AAAA', 'data:image/png;base64,BBBB'] },
    { id: 'a2', role: 'assistant', content: '', pending: true },
    { id: 'n1', role: 'note', content: 'an Oracle note' },
  ],
};

test('chatMarkdown: title, who said what, the model, cited web pages; no thinking', () => {
  const md = chatMarkdown(CHAT, { now: new Date('2026-12-20T18:00:00.000Z'), locale: 'en-US' });
  assert.match(md, /^# Plan a weekend in Lisbon\n\n_Saved from Oracle on /);
  assert.match(md, /\*\*You\*\* · .*\n\nWhere should I stay\?/);
  assert.match(md, /\*\*Oracle\*\* \(Gemma 4 12B\) · /);
  assert.match(md, /Try \*\*Alfama\*\* for the views \[1\]\.\n\n```bash\necho hi\n```/);
  assert.match(md, /Sources:\n\n1\. \[Lisbon  guide\]\(https:\/\/example\.org\/lisbon%20%28old%29\)/);
  assert.doesNotMatch(md, /Not cited|notes\.pdf/);
  assert.doesNotMatch(md, /secret thoughts/);
  assert.match(md, /_\[2 pictures\]_/);
  assert.doesNotMatch(md, /an Oracle note/);
  assert.equal((md.match(/^---$/gm) || []).length, 3, 'three messages: the pending reply is left out');
  assert.ok(md.endsWith('\n') && !md.endsWith('\n\n'), 'one new line at the end');
  assert.doesNotMatch(md, /\n{3,}/);
});

test('chatMarkdown and chatFileName: an untitled chat and awkward names', () => {
  assert.match(chatMarkdown({ title: '', messages: [] }), /^# Oracle chat\n/);
  assert.equal(chatFileName({ title: '' }), 'Oracle chat.md');
  assert.equal(chatFileName({ title: 'Plan a weekend in Lisbon' }), 'Plan a weekend in Lisbon.md');
  assert.equal(chatFileName({ title: 'What is 1/2 + 3:4?' }), 'What is 1-2 + 3-4-.md');
  assert.equal(chatFileName({ title: 'notes.md' }), 'notes.md');
  assert.ok(chatFileName({ title: 'x'.repeat(300) }).length <= 83);
});

// ---- appearance --------------------------------------------------------------------------------

test('appearance: defaults, saved choices and what an unknown value reads as', () => {
  const store = memoryStore();
  assert.deepEqual(appearance(store), { textSize: 'default', chatWidth: 'standard', codeWrap: 'scroll' });
  assert.deepEqual(appearanceClasses(appearance(store)), []);
  const root = fakeRoot();
  let a = setAppearance('textSize', 'large', { store, root });
  assert.equal(a.textSize, 'large');
  assert.equal(store.getItem('oracle.textSize'), 'large');
  assert.ok(root.set.has('text-large'));
  a = setAppearance('chatWidth', 'wide', { store, root });
  a = setAppearance('codeWrap', 'wrap', { store, root });
  assert.deepEqual([...root.set].sort(), ['chat-wide', 'code-wrap', 'text-large']);
  // Back to a default: nothing is stored for it and its class goes.
  setAppearance('textSize', 'default', { store, root });
  assert.equal(store.getItem('oracle.textSize'), null);
  assert.ok(!root.set.has('text-large') && !root.set.has('text-small'));
  // Unknown names and values change nothing.
  setAppearance('textSize', 'huge', { store, root });
  setAppearance('colour', 'pink', { store, root });
  assert.deepEqual(appearance(store), { textSize: 'default', chatWidth: 'wide', codeWrap: 'wrap' });
  assert.deepEqual(appearance(memoryStore({ 'oracle.textSize': 'gigantic' })).textSize, 'default');
  const small = fakeRoot();
  applyAppearance(small, { textSize: 'small', chatWidth: 'standard', codeWrap: 'scroll' });
  assert.deepEqual([...small.set], ['text-small']);
  assert.deepEqual(TEXT_SIZES.map((t) => t.value), ['small', 'default', 'large']);
  assert.deepEqual(CHAT_WIDTHS.map((t) => t.value), ['standard', 'wide']);
  assert.deepEqual(CODE_WRAPS.map((t) => t.value), ['scroll', 'wrap']);
});

test('appearance: a store that throws is the same as none', () => {
  const bad = { getItem: () => { throw new Error('denied'); }, setItem: () => { throw new Error('denied'); }, removeItem: () => { throw new Error('denied'); } };
  assert.deepEqual(appearance(bad), { textSize: 'default', chatWidth: 'standard', codeWrap: 'scroll' });
  const root = fakeRoot();
  assert.doesNotThrow(() => setAppearance('textSize', 'small', { store: bad, root }));
  assert.ok(root.set.has('text-small'), 'the page still shows the choice');
});

// ---- the quick jump's order --------------------------------------------------------------------

test('paletterank: whole label > start > word start > inside > letters in order', () => {
  assert.equal(fold('Café Déjà'), 'cafe deja');
  assert.equal(scoreWord('new chat', 'new chat'), 100);
  assert.equal(scoreWord('new', 'new chat'), 80);
  assert.equal(scoreWord('chat', 'new chat'), 60);
  assert.equal(scoreWord('hat', 'new chat'), 40);
  assert.ok(scoreWord('nwc', 'new chat') > 0 && scoreWord('nwc', 'new chat') < 40);
  assert.ok(scoreWord('nc', 'new chat') > scoreWord('nwt', 'new chat'), 'fewer gaps score higher');
  assert.equal(scoreWord('z', 'new chat'), 0);
  assert.equal(scoreWord('x', 'xylophone'), 80);
  assert.equal(scoreWord('q', 'a quiet place'), 60);
  assert.equal(scoreWord('e', 'abcde'), 40);
  assert.equal(scoreWord('ec', 'new chat') > 0, true);
});

test('paletterank: every word must match; keywords count a little less; ties keep their order', () => {
  const items = [
    { label: 'Plan a weekend in Lisbon' },
    { label: 'Explain how transformers work' },
    { label: 'Settings: Appearance', keywords: ['font', 'text size'] },
    { label: 'Settings: General', keywords: ['preferences'] },
    { label: 'New chat', keywords: ['start'] },
    { label: 'Café near the river' },
  ];
  assert.deepEqual(rank(items, 'plan lis').map((x) => x.label), ['Plan a weekend in Lisbon']);
  assert.deepEqual(rank(items, 'lisbon plan').map((x) => x.label), ['Plan a weekend in Lisbon']);
  assert.deepEqual(rank(items, 'cafe').map((x) => x.label), ['Café near the river']);
  assert.deepEqual(rank(items, 'font').map((x) => x.label), ['Settings: Appearance']);
  assert.deepEqual(rank(items, 'settings').map((x) => x.label), ['Settings: Appearance', 'Settings: General']);
  assert.equal(rank(items, 'settings gen')[0].label, 'Settings: General');
  assert.equal(rank(items, 'new')[0].label, 'New chat');
  assert.deepEqual(rank(items, 'zzz'), []);
  assert.equal(rank(items, '').length, items.length, 'nothing typed: everything, in order');
  assert.equal(rank(items, '', 2).length, 2);
  assert.ok(scoreItem('plan a weekend', items[0]) >= 80, 'the whole query at the start of the label');
});
