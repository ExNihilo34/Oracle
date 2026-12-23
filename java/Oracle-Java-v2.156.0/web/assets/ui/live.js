// Settings → Tools → Live information (Oracle 3.4): the switch, where the user is and the units.
// The words and the decisions are in ui/livestate.js (unit-tested); this module draws.
//
// Only the PC itself may change the switch and the location (access.js); another device reads
// them in words, which also say that the PC's place is used for every device. The units are for
// every device. The place itself comes from GET /api/live/status: the PC finds it in the
// background, so the page asks again while it is looking.
import { api } from '../api.js';
import { h } from './dom.js';
import { state } from './store.js';
import { toast } from './toasts.js';
import { onPC } from './access.js';
import {
  liveSupported, LOCATION_MODES, UNIT_CHOICES, MAX_PLACE, POLL_MS, T, cleanPlace, locationView, unitsLine,
  stillLooking, linkedHome, modeText, inUse,
} from './livestate.js';

/**
 * The group for Settings → Tools, or null on a PC without live information. `kit` is the page's
 * own building blocks: row, group, selectControl, settingSwitch, pcOnlyNote, saveSettings, hostWord.
 */
export function liveSettings(ctx, kit) {
  if (!liveSupported(state.status)) return null;
  const pc = onPC(state.auth);
  const host = kit.hostWord();
  let live = null; // GET /api/live/status, once it answered
  let polls = 0;
  let timer = 0;
  let gone = false;
  let seq = 0;

  const dot = h('span', { class: 'dot', 'aria-hidden': 'true' });
  const placeText = h('span', {}, T.finding);
  const placeLine = h('div', { class: 'row-desc machine-state live-place', role: 'status' }, dot, placeText);
  const modeDesc = h('div', { class: 'row-desc' });
  const unitsDesc = h('div', { class: 'row-desc' });
  const checkBtn = pc ? h('button', { type: 'button', class: 'btn btn-secondary btn-sm', 'data-focus-key': 'live-check' }, T.check) : null;
  // (Another device reads the switch in words.)
  const onWords = pc ? null : h('span', { class: 'row-value' }, state.settings?.liveInfo === true ? 'On' : 'Off');

  const settings = () => state.settings || {};
  const modeNow = () => (LOCATION_MODES.some((m) => m.value === settings().location) ? settings().location : 'auto');

  function paint() {
    const s = settings();
    const { on, mode: way } = inUse(live, s, pc);
    const view = locationView(live ? { ...live, enabled: on, mode: way } : { enabled: on, mode: way, looking: true });
    dot.className = `dot ${view.dot}`.trim();
    placeText.textContent = view.text;
    // ("Don't use my location" says it all: no second line that repeats it.)
    placeLine.hidden = on && way === 'off';
    modeDesc.textContent = modeText(way, pc);
    // (Switched off, another device has nothing to read about a location: the place line says so.)
    modeDesc.hidden = !pc && !on;
    if (onWords) onWords.textContent = on ? 'On' : 'Off';
    unitsDesc.textContent = unitsLine(live, s);
    if (placeRow) placeRow.hidden = way !== 'manual';
    if (checkBtn) checkBtn.hidden = way !== 'auto' || !on;
  }

  async function load() {
    const mine = ++seq;
    clearTimeout(timer);
    try {
      const got = await api.get('/api/live/status');
      if (gone || mine !== seq) return;
      live = got && typeof got === 'object' ? got : null;
    } catch {
      if (gone || mine !== seq) return;
      live = null; // (the page keeps what the settings say; the next change asks again)
    }
    paint();
    if (stillLooking(live, polls)) {
      polls += 1;
      timer = setTimeout(load, POLL_MS);
    }
  }
  const reload = () => { polls = 0; load(); };

  // -- where you are, typed (the PC only) ------------------------------------------------------
  let box = null;
  let placeRow = null;
  if (pc) {
    box = h('input', { class: 'input', type: 'text', value: settings().locationPlace || '', placeholder: T.placeHint, maxlength: String(MAX_PLACE), 'aria-labelledby': 'set-live-place', spellcheck: 'false', autocomplete: 'off' });
    const savePlace = () => {
      const words = cleanPlace(box.value);
      if (words === null) { box.classList.add('is-invalid'); return; }
      if (words === (settings().locationPlace || '')) return;
      box.classList.remove('is-invalid');
      kit.saveSettings({ locationPlace: words }).then(reload).catch(() => box.classList.add('is-invalid'));
    };
    box.addEventListener('blur', savePlace);
    box.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); savePlace(); } });
    box.addEventListener('input', () => box.classList.remove('is-invalid'));
    placeRow = kit.row({ label: T.place, id: 'set-live-place', desc: T.placeHint, control: box, cls: 'wrap-control live-place-row' });
    checkBtn.addEventListener('click', async () => {
      if (checkBtn.getAttribute('aria-disabled') === 'true') return;
      checkBtn.setAttribute('aria-disabled', 'true');
      checkBtn.replaceChildren(h('span', { class: 'spinner', 'aria-hidden': 'true' }), T.checking);
      seq += 1; // (an answer that was on its way is older than this one)
      clearTimeout(timer);
      try {
        live = await api.post('/api/live/locate', {});
        if (!gone) paint();
      } catch (err) {
        toast(err.message, { kind: 'error' });
      }
      checkBtn.removeAttribute('aria-disabled');
      checkBtn.replaceChildren(T.check);
    });
  }

  // -- the rows -----------------------------------------------------------------------------------
  // (Another device has no control here: the line under the label says what the PC uses.)
  const mode = pc
    ? kit.selectControl(LOCATION_MODES.map((m) => ({ value: m.value, label: m.label })), modeNow(), (v) => {
      if (v === modeNow()) return;
      kit.saveSettings({ location: v }).then(reload).catch(() => mode.setValue(modeNow()));
    }, T.location)
    : null;
  const units = kit.selectControl(UNIT_CHOICES.map((u) => ({ value: u.value, label: u.label })), settings().units || 'auto', (v) => {
    if (v === (settings().units || 'auto')) return;
    kit.saveSettings({ units: v }).then(reload).catch(() => units.setValue(settings().units || 'auto'));
  }, T.units[0]);
  const onSwitch = pc ? kit.settingSwitch('liveInfo', T.on[0]) : onWords;

  const home = linkedHome(state.status);
  const section = kit.group(T.heading, [
    kit.row({ label: T.on[0], desc: T.on[1], control: onSwitch }),
    kit.row({ label: T.location, desc: h('div', {}, modeDesc, placeLine, checkBtn ? h('div', { class: 'live-check' }, checkBtn) : null), control: mode, cls: mode ? 'wrap-control' : '' }),
    placeRow,
    kit.row({ label: T.units[0], desc: unitsDesc, control: units, cls: 'wrap-control' }),
    home ? h('div', { class: 'row' }, h('div', { class: 'row-text' }, h('div', { class: 'row-desc live-linked' }, T.linked(home)))) : null,
  ], { note: T.services(host, pc) });
  section.append(h('p', { class: 'group-note' }, T.needs));
  if (!pc) section.append(kit.pcOnlyNote(T.pcOnly(host)));

  ctx.watch('settings', () => {
    // Changed somewhere else (another window or device): the controls follow.
    const s = settings();
    const sw = section.querySelector(`.switch[aria-label="${T.on[0]}"]`);
    if (sw) sw.setAttribute('aria-checked', String(s.liveInfo === true));
    if (mode) mode.setValue(modeNow());
    units.setValue(s.units || 'auto');
    if (box && document.activeElement !== box) box.value = s.locationPlace || '';
    paint();
  });
  const keyOf = (s) => [s.liveInfo === true, s.location, s.locationPlace, s.units].join('|');
  let last = keyOf(settings());
  ctx.watch('settings', () => {
    // What decides the place changed (here or somewhere else): ask the PC what it uses now.
    const key = keyOf(settings());
    if (key !== last) reload();
    last = key;
  });
  ctx.cleanup(() => { gone = true; clearTimeout(timer); });
  paint();
  load();
  return section;
}
