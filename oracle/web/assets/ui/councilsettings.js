// Settings → Council (Oracle 2.3): the Council button and the style new chats start with; for each
// style its own lineup: the seats (add and remove them in Merge, Review, Debate and Route; three
// fixed roles in the Triumvirate and the Magi), each seat's name, role, model and own words, the
// chair, and the style's options; then how the seats run (answer length, side by side, models
// loaded at once). Every change is saved at once (text after a short pause); the PC checks it and
// says why when it can't keep it. Words and rules: ui/council.js.
//
// councilPage(ctx, sub, kit): sub is the style shown first ("#/settings/council/magi"); kit holds
// the building blocks of ui/settings.js (row, group, pageHead, selectControl, saveSettings,
// settingSwitch), as for the screen control section.
import { h, icon, segmented, keepFocus, isPhone } from './dom.js';
import { state } from './store.js';
import { linkedHome } from './livestate.js';
import { refreshModels, sortedModels } from './modelpicker.js';
import {
  T, STORED_STYLES, FLEX_STYLES, FIXED_STYLES, CHAIR_STYLES, ROLES, ROLE_KEYS, CHAIR_WORDS, OPTIONS,
  LENGTHS, LENGTH_WORDS, MAX_SEATS, MAX_NAME, MAX_INSTRUCTIONS, STYLES, styleWords, lineupOf, withLineup, addSeat,
  removeSeat, updateSeat, canAddSeat, canRemoveSeat, seatProblem, sameModelNote, modelChoices, seatModelProblem,
  roleLabel, roleHelp, optionValue, defaultStyle,
} from './council.js';

const TEXT_PAUSE_MS = 700;
const KEYS = ['council', 'councilDefault', 'councilLineups', 'councilLength', 'councilSideBySide', 'councilModelsAtOnce'];
/** The council's settings as one string, to tell a change from elsewhere from this page's own. */
const councilJSON = (settings) => JSON.stringify(KEYS.map((k) => settings?.[k]));

export function councilPage(ctx, sub, kit) {
  const { row, group, pageHead, selectControl, saveSettings, settingSwitch } = kit;
  let style = STORED_STYLES.includes(sub) ? sub : 'merge';
  // Changes not saved yet: a seat that can't be kept yet (a custom role without its words), and
  // text that is still being typed. The page shows these; the settings show what the PC has.
  let pending = null; // {style, lineup}
  let textTimer = null;

  const models = () => sortedModels(state.models?.models || []);
  if (!state.models) refreshModels();

  const current = () => (pending && pending.style === style ? pending.lineup : lineupOf(state.settings, style));

  // What the page shows (councilJSON). The page's own saves change the settings at once (and
  // again when the PC answers): that needs no redraw, which could replace a control between the
  // press and the release of a click. A change from elsewhere, or a save the PC refused, does.
  let shown = '';

  /** Save some settings; the page has drawn the change already. */
  function persist(patch) {
    shown = councilJSON({ ...state.settings, ...patch });
    return saveSettings(patch).catch(() => { /* (the PC said why; the settings went back, and so does the page) */ });
  }

  /**
   * Save a style's lineup. redraw: draw the seats again (a seat added, removed, or given another
   * role or model); typed text needs none.
   */
  function save(lineup, { redraw = true } = {}) {
    clearTimeout(textTimer);
    textTimer = null;
    if (lineup.seats.some((x) => seatProblem(x))) {
      pending = { style, lineup }; // (kept on the page until it can be saved)
    } else {
      pending = null;
      persist({ councilLineups: withLineup(state.settings, style, lineup) });
    }
    if (redraw) keepFocus(page, renderStyle);
    else renderWarnings();
  }

  /** Text typed into a seat: saved after a short pause, at once when the field is left. */
  function typed(lineup) {
    pending = { style, lineup };
    clearTimeout(textTimer);
    textTimer = setTimeout(() => save(current(), { redraw: false }), TEXT_PAUSE_MS);
    renderWarnings();
  }

  function flushText() {
    if (textTimer) save(current(), { redraw: false });
  }
  ctx.cleanup(flushText);

  // ---- the parts of the page ---------------------------------------------------------------

  const general = h('div');
  const elsewhereText = h('span');
  const elsewhere = h('p', { class: 'council-warn', role: 'status' }, icon('warning', 14), elsewhereText);
  const stylePickHome = h('div', { class: 'council-style-pick' });
  const styleHelp = h('p', { class: 'council-style-help' });
  const seatsHome = h('div');
  const chairHome = h('div');
  const optionsHome = h('div');
  const runHome = h('div');

  /** Another machine's chats are shown here: that machine answers with its own seats. */
  function renderHome() {
    const home = linkedHome(state.status);
    elsewhere.hidden = !home;
    elsewhereText.textContent = home ? T.elsewhere(home) : '';
  }

  function renderGeneral() {
    const s = state.settings || {};
    const defaultPick = selectControl(STYLES.map((v) => ({ value: v, label: styleWords(v).label })), defaultStyle(s),
      (v) => persist({ councilDefault: v }), 'New chats start with');
    general.replaceChildren(group('Council', [
      row({ label: 'Council button', desc: 'Show the Council button in the message box, where each chat picks its style.', control: settingSwitch('council', 'Council button') }),
      row({ label: 'New chats start with', desc: 'You can change the style of any chat with the Council button.', control: defaultPick }),
    ]));
  }

  function renderStylePick() {
    const options = STORED_STYLES.map((v) => ({ value: v, label: styleWords(v).label }));
    const pick = isPhone()
      ? selectControl(options, style, (v) => showStyle(v), 'Style')
      : segmented(options, style, (v) => showStyle(v), { label: 'Style', block: true });
    stylePickHome.replaceChildren(pick);
    styleHelp.textContent = `${styleWords(style).help}.`;
  }

  function showStyle(next) {
    if (next === style) return;
    flushText();
    style = next;
    pending = null;
    keepFocus(page, renderStyle);
  }

  function seatCard(lineup, seat, i) {
    const fixed = FIXED_STYLES.includes(style);
    const problem = seatProblem(seat);
    const name = h('input', {
      class: 'input council-seat-name', type: 'text', value: seat.name || '', maxlength: String(MAX_NAME),
      'aria-label': `Name of seat ${i + 1}`, placeholder: roleLabel(seat.role), autocomplete: 'off', spellcheck: 'false',
      'data-focus-key': `seat-name-${seat.id}`,
    });
    name.addEventListener('input', () => typed(updateSeat(current(), seat.id, { name: name.value })));
    name.addEventListener('blur', flushText);
    name.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); name.blur(); } });

    const head = h('div', { class: 'council-seat-head' }, h('span', { class: 'council-seat-n', 'aria-hidden': 'true' }, String(i + 1)), name);
    if (canRemoveSeat(style, lineup)) {
      const remove = h('button', { type: 'button', class: 'icon-btn sm council-seat-remove', 'aria-label': `Remove ${seat.name || `seat ${i + 1}`}`, 'data-tip': 'Remove seat', 'data-focus-key': 'seat-remove' }, icon('trash', 16));
      remove.addEventListener('click', () => save(removeSeat(style, current(), seat.id)));
      head.appendChild(remove);
    }

    const roleControl = fixed
      ? h('div', { class: 'council-fixed-role', 'data-tip': 'Each of the three roles has its own seat' },
        h('span', { class: 'council-role-name' }, roleLabel(seat.role)), icon('lock', 14))
      : selectControl(ROLE_KEYS.map((r) => ({ value: r, label: ROLES[r].label })), seat.role,
        (v) => save(updateSeat(current(), seat.id, { role: v })), `Role of ${seat.name || `seat ${i + 1}`}`);
    if (!fixed) roleControl.dataset.focusKey = `seat-role-${seat.id}`;
    const modelControl = selectControl(modelChoices(models(), seat.model), seat.model || '',
      (v) => save(updateSeat(current(), seat.id, { model: v })), `Model of ${seat.name || `seat ${i + 1}`}`);
    modelControl.classList.add('council-model-btn');
    modelControl.dataset.focusKey = `seat-model-${seat.id}`;
    // (A model that is gone: until another one is chosen, the seat sits out, or in the Triumvirate
    // and the Magi, where every role has its part, the chat's model takes it. Not known while the
    // list of models is still loading.)
    const gone = state.models ? seatModelProblem(models(), seat.model) : '';

    const fields = h('div', { class: 'council-seat-fields' },
      h('div', { class: 'council-field' }, h('span', { class: 'council-field-label' }, 'Role'), roleControl),
      h('div', { class: 'council-field' }, h('span', { class: 'council-field-label' }, 'Model'), modelControl));

    const words = h('textarea', {
      class: 'input council-seat-words', rows: '2', maxlength: String(MAX_INSTRUCTIONS),
      'aria-label': `Own words for ${seat.name || `seat ${i + 1}`}`, 'data-focus-key': `seat-words-${seat.id}`,
      placeholder: seat.role === 'custom' ? 'How this seat should work, for example: “Answer as a careful family doctor.”' : 'Anything else this seat should keep in mind (optional)',
    });
    words.value = seat.instructions || '';
    words.addEventListener('input', () => {
      typed(updateSeat(current(), seat.id, { instructions: words.value }));
      showProblem(seatProblem({ ...seat, instructions: words.value }));
    });
    words.addEventListener('blur', flushText);
    const showWords = seat.role === 'custom' || !!(seat.instructions || '').trim();
    const wordsBox = h('div', { class: 'council-seat-words-box', hidden: !showWords }, words);
    const addWords = h('button', { type: 'button', class: 'link-btn council-add-words', hidden: showWords,
      'data-focus-key': `seat-add-words-${seat.id}` }, 'Add own words');
    addWords.addEventListener('click', () => {
      wordsBox.hidden = false;
      addWords.hidden = true;
      words.focus();
    });

    const help = h('p', { class: 'council-seat-help' }, h('span', {}, roleHelp(seat.role)), addWords);
    const notes = [];
    if (gone) notes.push(h('p', { class: 'council-seat-warn' }, icon('warning', 14), `${gone} ${fixed ? T.seatStandIn : T.seatSitsOut}`));
    // What keeps the seat from being saved (a role of its own with no words yet): it goes as soon
    // as there are words, and comes back if they are deleted again.
    const problemId = `seat-problem-${seat.id}`;
    const problemText = h('span');
    const problemNote = h('p', { class: 'council-seat-warn', id: problemId, role: 'alert' }, icon('warning', 14), problemText);
    notes.push(problemNote);
    const card = h('div', { class: 'council-seat', 'data-seat': seat.id, 'data-role': seat.role },
      head, fields, help, wordsBox, ...notes);
    function showProblem(text) {
      problemNote.hidden = !text;
      problemText.textContent = text || '';
      card.classList.toggle('has-problem', !!text);
      if (text) {
        words.setAttribute('aria-invalid', 'true');
        words.setAttribute('aria-describedby', problemId);
      } else {
        words.removeAttribute('aria-invalid');
        words.removeAttribute('aria-describedby');
      }
    }
    showProblem(problem);
    return card;
  }

  let warnEl = null;
  function renderWarnings() {
    if (!warnEl) return;
    const note = style === 'triumvirate' ? sameModelNote(current()) : '';
    warnEl.hidden = !note;
    warnEl.replaceChildren(...(note ? [icon('info', 14), h('span', {}, note)] : []));
  }

  function renderSeats() {
    const lineup = current();
    const flex = FLEX_STYLES.includes(style);
    let action = null;
    if (flex) {
      action = h('button', { type: 'button', class: 'btn btn-secondary btn-sm council-add', disabled: !canAddSeat(style, lineup) },
        icon('plus', 14), 'Add a seat');
      action.addEventListener('click', () => {
        const next = addSeat(style, current());
        save(next);
        requestAnimationFrame(() => seatsHome.querySelector(`[data-seat="${next.seats[next.seats.length - 1].id}"] .council-seat-name`)?.focus());
      });
    }
    const count = flex ? `${lineup.seats.length} of ${MAX_SEATS}` : 'One for each role';
    warnEl = h('p', { class: 'group-note council-warn', hidden: true });
    const notes = [];
    if (style === 'review') notes.push('Seat 1 writes the answer and the final reply; every other seat critiques it. A single seat critiques its own draft.');
    if (style === 'route') notes.push('Only the seat the chair picks answers, so a route costs about as much as one model.');
    if (style === 'triumvirate') notes.push('The Reviewer writes the contract first; the Builder answers, fixes what the review finds and delivers the final reply.');
    if (style === 'magi') notes.push('Routine and consequential replies need 2 of 3 votes; a critical one needs all 3, and one “no” stops it.');
    const section = h('section', { class: 'group council-seats-group' },
      h('div', { class: 'group-label' }, h('span', {}, `Seats · ${count}`), action),
      h('div', { class: 'council-seat-list' }, ...lineup.seats.map((s, i) => seatCard(lineup, s, i))),
      notes.length ? h('p', { class: 'group-note' }, notes.join(' ')) : null,
      warnEl);
    seatsHome.replaceChildren(section);
    renderWarnings();
  }

  function renderChair() {
    if (!CHAIR_STYLES.includes(style)) {
      chairHome.replaceChildren();
      return;
    }
    const lineup = current();
    const chair = typeof lineup.chair === 'string' ? lineup.chair : '';
    const pick = selectControl(modelChoices(models(), chair), chair, (v) => save({ ...current(), chair: v }), 'Model of the chair');
    pick.classList.add('council-model-btn');
    pick.dataset.focusKey = 'chair-model';
    const gone = state.models ? seatModelProblem(models(), chair) : '';
    chairHome.replaceChildren(group('Chair', [row({ label: 'Chair’s model', desc: CHAIR_WORDS[style], control: pick, cls: 'wrap-control' })],
      gone ? { note: `${gone} ${T.chairStandIn}` } : {}));
  }

  function renderOptions() {
    const opts = OPTIONS[style] || [];
    if (!opts.length) {
      optionsHome.replaceChildren();
      return;
    }
    const rows = opts.map((o) => {
      const lineup = current();
      const value = optionValue(lineup, o);
      let control;
      if (o.bool) {
        control = h('button', { type: 'button', role: 'switch', class: 'switch', 'aria-checked': String(value), 'aria-label': o.label });
        control.addEventListener('click', () => {
          const next = control.getAttribute('aria-checked') !== 'true';
          control.setAttribute('aria-checked', String(next));
          save({ ...current(), [o.key]: next }, { redraw: false });
        });
      } else {
        const choices = [];
        for (let n = o.min; n <= o.max; n++) choices.push({ value: n, label: String(n) });
        control = segmented(choices, value, (v) => save({ ...current(), [o.key]: Number(v) }, { redraw: false }), { label: o.label });
        for (const b of control.children) b.dataset.focusKey = `${o.key}-${b.dataset.value}`;
      }
      return row({ label: o.label, desc: o.help, control });
    });
    optionsHome.replaceChildren(group('Options', rows));
  }

  function renderRun() {
    const s = state.settings || {};
    const length = segmented(LENGTHS.map((v) => ({ value: v, label: LENGTH_WORDS[v].label })), LENGTHS.includes(s.councilLength) ? s.councilLength : 'normal',
      (v) => persist({ councilLength: v }), { label: 'Answer length' });
    const atOnce = Number.isInteger(s.councilModelsAtOnce) ? Math.min(3, Math.max(1, s.councilModelsAtOnce)) : 1;
    const loaded = segmented([1, 2, 3].map((n) => ({ value: n, label: String(n) })), atOnce,
      (v) => persist({ councilModelsAtOnce: Number(v) }), { label: 'Models loaded at once' });
    for (const b of loaded.children) b.dataset.focusKey = `at-once-${b.dataset.value}`;
    runHome.replaceChildren(group('How the seats work', [
      row({ label: 'Answer length', desc: 'How much each seat may write. The final reply isn’t limited by this.', control: length, cls: 'wrap-control' }),
      row({ label: 'Run seats at the same time', desc: 'Seats on one model write together, and different models load side by side as far as “Models loaded at once” allows. Needs plenty of memory.', control: settingSwitch('councilSideBySide', 'Run seats at the same time') }),
      row({ label: 'Models loaded at once', desc: 'How many models llama.cpp may keep in memory together. Keep 1 on a graphics card with 8 GB; llama.cpp restarts when you change it.', control: loaded, cls: 'wrap-control' }),
    ], { note: atOnce > 1 ? T.manyMemory(atOnce) : T.oneMemory }));
  }

  function renderStyle() {
    renderStylePick();
    renderSeats();
    renderChair();
    renderOptions();
  }

  function render() {
    shown = councilJSON(state.settings);
    renderHome();
    renderGeneral();
    renderStyle();
    renderRun();
  }

  const typing = () => {
    const a = document.activeElement;
    return !!a && page.contains(a) && (a.tagName === 'INPUT' || a.tagName === 'TEXTAREA');
  };

  const page = h('div', { class: 'council-settings' }, pageHead('Council'), h('p', { class: 'page-intro' }, T.intro), elsewhere, general,
    h('section', { class: 'group council-style-group' }, h('div', { class: 'group-label' }, h('span', {}, 'Styles')), stylePickHome, styleHelp),
    seatsHome, chairHome, optionsHome, runHome);
  render();
  // Changed somewhere else (another device, the PC's own page) or refused by the PC: draw again,
  // keeping the keyboard where it was. Not while a name or own words are being typed: the page
  // follows once the field is left.
  let stale = false;
  ctx.watch('settings', () => {
    if (councilJSON(state.settings) === shown) return;
    if (textTimer || typing()) { stale = true; return; }
    stale = false;
    keepFocus(page, render);
  });
  ctx.watch('status', renderHome);
  ctx.watch('models', () => { if (!typing()) keepFocus(page, renderStyle); });
  page.addEventListener('focusout', () => {
    requestAnimationFrame(() => {
      if (stale && !textTimer && !typing()) {
        stale = false;
        keepFocus(page, render);
      }
    });
  });
  return page;
}
