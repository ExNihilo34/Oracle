// First-run setup: (1) welcome + detected hardware, (2) install llama.cpp, (3) pick a model,
// (4) done. Card-less, centred, over the faint background animation.
//
// Setup closes by itself (into the chat) when the server says it is done (Status.firstRun turns
// false) and this page didn't do it: setup was finished from the tray or another tab, or a model
// became ready. On a paired device llama.cpp can't be installed (the PC refuses it), so step 2
// waits for the PC instead of offering the Install button.
//
// A step is drawn once and then updated in place: progress (several updates a second) goes into
// the elements that show it, and choosing an option only moves the mark. The step is redrawn when
// it changes state (installing, installed, a model arrived); keyboard focus then goes back to the
// control in the same place.
import { api } from '../api.js';
import { h, icon, mark, fmtGB, progressBar, setProgress, pct, metaLine, keepFocus, radioKeys } from './dom.js';
import { state, on } from './store.js';
import { startRain } from '../rain.js';
import { toast } from './toasts.js';
import { onPC, setupDoneElsewhere } from './access.js';
import { downloadSlot, downloadState, downloadFraction } from './downloads.js';
import { openLogsDialog } from './settings.js';

const BACKEND_INFO = {
  cuda: ['CUDA', 'Fastest on NVIDIA graphics cards'],
  vulkan: ['Vulkan', 'Works on most graphics cards (NVIDIA, AMD, Intel)'],
  hip: ['ROCm', 'For AMD Radeon graphics cards'],
  sycl: ['SYCL', 'For Intel Arc graphics cards'],
  cpu: ['Processor only', 'Works on every PC, but slower'],
};
const VC_REDIST_URL = 'https://aka.ms/vc14/vc_redist.x64.exe';
const VC_REDIST_RE = /https:\/\/aka\.ms\/[\w./-]*vc_redist[\w.-]*/i;
const SETTINGS_LOGS_RE = /\s*Details are in Settings → Logs\./;
const RETRY_PATIENCE_MS = 6000;

/**
 * An install problem in words, with what the owner can do about it next to it: the Microsoft
 * download as a real link when the Visual C++ runtime is what is missing, and the log.
 */
function installProblem(message, { vcMissing = false, details = true } = {}) {
  const url = VC_REDIST_RE.exec(message)?.[0] || '';
  // The address is offered as a link below; in the sentence it reads better in words. Settings
  // can't be opened during setup, so the PC's pointer to Settings → Logs is left out: "Show
  // details" below opens the same log.
  const text = (url ? message.replace(url, 'Microsoft') : message).replace(SETTINGS_LOGS_RE, '').trim();
  const links = [];
  if (url || vcMissing) {
    links.push(h('a', { class: 'link-btn', href: url || VC_REDIST_URL, target: '_blank', rel: 'noopener noreferrer' }, 'Download it from Microsoft', icon('external', 14)));
  }
  if (details) {
    const show = h('button', { type: 'button', class: 'link-btn' }, 'Show details');
    show.addEventListener('click', () => openLogsDialog({ source: 'app' }));
    links.push(show);
  }
  return h('div', { class: 'form-error install-problem', role: 'alert' }, icon('alert', 16),
    h('div', { class: 'install-problem-text' }, h('span', {}, text), links.length ? h('div', { class: 'install-problem-links' }, links) : null));
}

export function mountOnboarding(container, { onDone }) {
  const canvas = h('canvas', { class: 'rain', 'aria-hidden': 'true' });
  const progress = h('div', { class: 'onboard-progress', role: 'progressbar', 'aria-valuemin': '1', 'aria-valuemax': '4' },
    h('span'), h('span'), h('span'), h('span'));
  const stepBox = h('div', {});
  const screen = h('div', { class: 'screen', role: 'main' },
    canvas,
    h('div', { class: 'screen-brand' }, mark(18), h('span', { class: 'wordmark' }, 'Oracle')),
    h('div', { class: 'screen-inner onboard' }, progress, stepBox));
  container.replaceChildren(screen);
  const anim = startRain(canvas, { enabled: state.settings?.digitalRain !== false });

  let step = 0;
  let hardware = null;
  let engine = null;
  let backend = '';
  let catalog = null;
  let models = null;
  let chosen = '';
  let installError = '';
  // Set while llama.cpp is being started again from step 2: {moved} turns true once the PC's
  // status has left the error it was in.
  let retrying = null;
  let retryTimer = 0;
  // True once this page started an install or a download: then reaching "set up" is this page's own
  // doing, and its steps carry on instead of closing.
  let ownAction = false;
  let left = false;
  let bodyMin = 0; // step 2 keeps the height of its tallest state, so its buttons don't jump
  let live = null; // what the current step updates in place: {slots, hint, ...}
  const pc = onPC(state.auth);
  const subs = [];

  let entering = true; // animate a step only when it first appears, not on progress updates
  const go = (n) => {
    step = n;
    entering = true;
    bodyMin = 0;
    render();
    screen.scrollTop = 0;
    requestAnimationFrame(() => stepBox.querySelector('.btn-primary:not(:disabled):not([aria-disabled="true"])')?.focus({ preventScroll: true }));
  };

  function frame(n, title, lead, body, actions) {
    [...progress.children].forEach((s, i) => { s.className = i < n ? 'is-done' : i === n ? 'is-current' : ''; });
    progress.setAttribute('aria-valuenow', String(n + 1));
    progress.setAttribute('aria-label', `Step ${n + 1} of 4`);
    return h('section', { class: 'onboard-step', 'aria-labelledby': 'onboard-title' },
      h('div', { class: 'onboard-kicker' }, `Step ${n + 1} of 4`),
      h('h1', { id: 'onboard-title' }, title),
      h('p', { class: 'lead' }, lead),
      body ? h('div', { class: 'onboard-body' }, body) : null,
      h('div', { class: 'onboard-actions' }, actions));
  }

  const backButton = (to) => {
    const back = h('button', { type: 'button', class: 'btn btn-ghost btn-lg', 'data-focus-key': 'back' }, 'Back');
    back.addEventListener('click', () => go(to));
    return back;
  };

  /** A list of role="radio" choices: clicking one moves the mark (nothing is redrawn). */
  function choiceList(label, items, isChosen, onChoose) {
    const list = h('div', { class: 'choice-list', role: 'radiogroup', 'aria-label': label });
    let sync = () => {};
    for (const it of items) {
      const choice = h('button', { type: 'button', class: 'choice', role: 'radio', 'aria-checked': String(isChosen(it.value)), 'data-focus-key': `choice:${it.value}` },
        h('span', { class: 'choice-radio' }), it.content);
      choice.addEventListener('click', () => {
        for (const c of list.children) c.setAttribute('aria-checked', String(c === choice));
        sync();
        onChoose(it.value);
      });
      list.appendChild(choice);
    }
    sync = radioKeys(list);
    return list;
  }

  // ---- step 1: welcome -------------------------------------------------------------------
  function hwItem(iconName, name, detail) {
    return h('div', { class: 'hw-item' }, h('span', { class: 'row-icon' }, icon(iconName, 16)),
      h('div', { class: 'row-text' }, h('div', { class: 'hw-name' }, name), detail ? h('div', { class: 'hw-detail' }, detail) : null));
  }
  function welcome() {
    let list;
    if (!hardware) {
      list = h('div', { class: 'hw-list', 'aria-label': 'Checking your PC' },
        ...[0, 1, 2].map(() => h('div', { class: 'hw-item' }, h('span', { class: 'row-icon' }), h('div', { class: 'row-text' }, h('div', { class: 'skeleton-line', style: { width: '55%' } }), h('div', { class: 'skeleton-line', style: { width: '35%', height: '8px', marginTop: '8px' } })))));
    } else {
      const gpu = (hardware.gpus || []).find((g) => !g.integrated) || (hardware.gpus || [])[0];
      list = h('div', { class: 'hw-list', 'aria-label': 'Your PC' },
        gpu ? hwItem('monitor', gpu.name, gpu.vramBytes ? `${fmtGB(gpu.vramBytes)} video memory` : 'Graphics card')
          : hwItem('monitor', 'No graphics card found', 'Models will run on the processor (slower)'),
        hwItem('memory', `${fmtGB(hardware.ramBytes || 0)} memory`, hardware.ramFreeBytes ? `${fmtGB(hardware.ramFreeBytes)} free right now` : ''),
        hwItem('chip', hardware.cpu || 'Processor', [hardware.cores ? `${hardware.cores} cores` : '', hardware.threads ? `${hardware.threads} threads` : '', hardware.os || ''].filter(Boolean).join(' · ')));
    }
    const next = h('button', { type: 'button', class: 'btn btn-primary btn-lg', 'data-focus-key': 'next' }, 'Get started', icon('chevronRight', 16));
    next.addEventListener('click', () => go(1));
    return frame(0, 'Welcome to Oracle', 'Oracle runs AI models privately on this PC. Nothing you type leaves your computer. Setup takes a few minutes.',
      h('div', {}, h('div', { class: 'section-label', style: { marginTop: '0', marginBottom: '8px' } }, 'Your PC'), list), [h('div', { class: 'grow' }), next]);
  }

  // ---- step 2: llama.cpp -----------------------------------------------------------------
  function engineStep() {
    const es = state.status?.engine || {};
    const sv = state.status?.server || {};
    const back = backButton(0);
    const vcMissing = engine?.vcRuntimeOk === false;
    if (es.state === 'ready') {
      const label = BACKEND_INFO[es.backend]?.[0] || es.backend || '';
      const installed = h('div', { class: 'install-done' }, icon('check', 18), h('span', {}, `llama.cpp ${es.version || ''}${label ? ` (${label})` : ''} is installed.`));
      const lead = 'Oracle uses llama.cpp, a free and open-source engine, to run models on your PC.';
      // Installed is not yet running: when llama.cpp can't start (most often the Visual C++ runtime
      // is missing on a fresh Windows), say so here, where something can be done about it. Nothing
      // further on works without it (a download needs it running), and Oracle doesn't start it
      // again by itself, so the way forward is "Try again", not Continue.
      const stuck = sv.state === 'error' && sv.message ? sv.message : '';
      if (stuck || retrying) {
        // While it starts the button stays where it is and keeps keyboard focus; it just does nothing.
        const again = h('button', { type: 'button', class: 'btn btn-primary btn-lg', 'aria-disabled': retrying ? 'true' : undefined, 'data-focus-key': 'next' },
          retrying ? [h('span', { class: 'spinner', 'aria-hidden': 'true' }), 'Starting…'] : 'Try again');
        again.addEventListener('click', () => { if (!retrying) startAgain(); });
        return frame(1, 'The AI engine is installed', lead,
          h('div', { style: { display: 'flex', flexDirection: 'column', gap: '12px' } }, installed,
            retrying ? h('div', { class: 'wait-line', role: 'status' }, h('span', { class: 'spinner', 'aria-hidden': 'true' }), h('span', {}, 'Starting llama.cpp…'))
              : installProblem(stuck, { vcMissing })),
          [back, h('div', { class: 'grow' }), again]);
      }
      const next = h('button', { type: 'button', class: 'btn btn-primary btn-lg', 'data-focus-key': 'next' }, 'Continue', icon('chevronRight', 16));
      next.addEventListener('click', () => go(2));
      return frame(1, 'The AI engine is ready', lead, h('div', { style: { display: 'flex', flexDirection: 'column', gap: '12px' } }, installed),
        [back, h('div', { class: 'grow' }), next]);
    }
    const installing = es.state === 'installing';
    const backends = engine?.backends || [];
    if (!backend) backend = backends[0] || 'cpu';
    if (!pc && !installing) {
      // Only the PC may install llama.cpp: say so, and move on by itself once it is installed there.
      return frame(1, 'Install the AI engine on your PC', 'Oracle uses llama.cpp, a free and open-source engine, to run models. For your security, it can only be installed on the PC running Oracle.',
        h('div', { class: 'install-status pc-only-wait' },
          h('div', { class: 'wait-line' }, h('span', { class: 'spinner', 'aria-hidden': 'true' }), h('span', {}, 'Waiting for llama.cpp to be installed on the PC…')),
          es.state === 'error' && es.message ? installProblem(es.message, { details: false }) : null),
        [back, h('p', { class: 'onboard-hint', role: 'status' }, 'This page moves on by itself once it’s installed.')]);
    }
    const problem = installing ? '' : (installError || (es.state === 'error' ? es.message || "llama.cpp couldn't be installed." : ''));
    let body;
    if (installing) {
      const msg = h('span', {}, es.message || 'Installing llama.cpp…');
      const percent = h('span', { class: 'tnum' }, pct(es.progress));
      const bar = progressBar(es.progress, 'thick', 'Installing llama.cpp');
      live = { install: { msg, percent, bar } };
      body = h('div', { class: 'install-status' }, h('div', { class: 'row-text' }, msg, percent), bar);
    } else if (!engine) {
      body = h('div', { class: 'choice-list' }, ...[0, 1].map(() => h('div', { class: 'choice' }, h('div', { class: 'skeleton-line', style: { width: '50%' } }))));
    } else {
      const list = choiceList('Engine version', backends.map((b, i) => {
        const [label, desc] = BACKEND_INFO[b] || [b, ''];
        return { value: b, content: [
          h('span', { class: 'choice-text' }, h('div', { class: 'hw-name' }, label), h('div', { class: 'row-desc' }, desc)),
          i === 0 ? h('span', { class: 'badge accent' }, 'Recommended') : null] };
      }), (b) => b === backend, (b) => { backend = b; });
      body = h('div', { style: { display: 'flex', flexDirection: 'column', gap: '12px' } }, list,
        problem ? installProblem(problem, { vcMissing }) : null);
    }
    // While it installs the button stays where it is and keeps keyboard focus; it just does nothing.
    const install = h('button', { type: 'button', class: 'btn btn-primary btn-lg', disabled: !installing && !engine, 'aria-disabled': installing ? 'true' : undefined, 'data-focus-key': 'next' },
      installing ? [h('span', { class: 'spinner', 'aria-hidden': 'true' }), 'Installing…'] : (problem ? 'Try again' : 'Install llama.cpp'));
    install.addEventListener('click', async () => {
      if (install.getAttribute('aria-disabled') === 'true') return;
      installError = '';
      const before = ownAction;
      ownAction = true; // before the request: the install may finish before its answer arrives
      install.setAttribute('aria-disabled', 'true');
      try {
        await api.post('/api/engine/install', { backend: backend === (engine?.backends || [])[0] ? 'auto' : backend });
      } catch (err) {
        ownAction = before;
        installError = err.message;
        render();
      }
    });
    return frame(1, 'Install the AI engine', 'Oracle uses llama.cpp, a free and open-source engine, to run models. We picked the best version for your hardware.',
      body, [back, h('div', { class: 'grow' }), install]);
  }

  /**
   * "Try again" when llama.cpp is installed but didn't start: ask the PC to start it. The answer
   * comes as status updates (starting, then running, or the problem again).
   */
  async function startAgain() {
    retrying = { moved: false };
    render();
    try {
      await api.post('/api/server/restart', {});
    } catch (err) {
      retrying = null;
      toast(err.message, { kind: 'error' });
      if (step === 1 && !left) render();
      return;
    }
    // A start that fails at once can end in the very status it began with. If nothing has moved
    // after a while, show what is there instead of waiting for ever.
    clearTimeout(retryTimer);
    retryTimer = setTimeout(() => {
      if (!retrying || left || ['starting', 'restarting'].includes(state.status?.server?.state)) return;
      retrying = null;
      if (step === 1) render();
    }, RETRY_PATIENCE_MS);
  }

  // ---- step 3: model ---------------------------------------------------------------------
  function modelStep() {
    const back = backButton(1);
    const downloads = state.status?.downloads || [];
    const body = h('div', { style: { display: 'flex', flexDirection: 'column', gap: '8px' } });
    const local = (models?.models || []).filter((m) => m.usable !== false);
    // A model that just arrived is chosen already when the list is drawn (not one redraw later).
    if (chosen && !local.some((m) => m.id === chosen)) chosen = '';
    if (!chosen && local.length) chosen = (local.find((m) => m.current) || local.find((m) => m.fit === 'gpu') || local[0]).id;
    const next = h('button', { type: 'button', class: 'btn btn-primary btn-lg', disabled: !chosen, 'data-focus-key': 'next' }, 'Continue', icon('chevronRight', 16));
    const slots = new Map();
    if (!models || !catalog) {
      body.append(...[0, 1, 2].map(() => h('div', { class: 'choice' }, h('div', { class: 'choice-text' }, h('div', { class: 'skeleton-line', style: { width: '45%' } }), h('div', { class: 'skeleton-line', style: { width: '70%', height: '8px', marginTop: '10px' } })))));
    } else {
      if (local.length) {
        body.appendChild(h('div', { class: 'section-label', style: { marginTop: '0' } }, 'On this PC'));
        body.appendChild(choiceList('Models on this PC', local.map((m) => ({
          value: m.id,
          content: h('span', { class: 'choice-text' }, h('div', { class: 'hw-name' }, m.name), metaLine(m, { cls: 'model-meta' })),
        })), (id) => id === chosen, (id) => { chosen = id; next.disabled = false; }));
      }
      const installedNames = new Set(local.map((m) => m.name));
      // Keep the choice short: models that run on this PC, best fit first, at most four. A download
      // that is running or stopped half-way always has its row, whatever its rank.
      const rank = { gpu: 0, partial: 1, cpu: 2 };
      const active = (c) => ['downloading', 'failed'].includes(downloadState(downloads.find((d) => d.id === c.id)));
      const fits = catalog.filter((c) => !installedNames.has(c.name) && c.fit !== 'too-big')
        .sort((a, b) => (rank[a.fit] ?? 3) - (rank[b.fit] ?? 3));
      const recs = [...fits.slice(0, 4), ...catalog.filter((c) => active(c) && !fits.slice(0, 4).includes(c))];
      if (recs.length) {
        body.appendChild(h('div', { class: 'section-label', style: { marginTop: local.length ? '16px' : '0' } }, local.length ? 'Or download another' : 'Recommended for your PC'));
        const list = h('div', { class: 'choice-list' });
        for (const c of recs) {
          const slot = downloadSlot({
            id: c.id, name: c.name, cls: 'choice-dl',
            progressText: () => 'Downloading',
            idle: (d, start) => {
              if (downloadState(d) === 'done') return h('span', { class: 'installed-label' }, icon('check', 14), 'Downloaded');
              const btn = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, icon('download', 14), 'Download');
              btn.addEventListener('click', () => start(btn));
              return btn;
            },
            onStart: () => {
              const before = ownAction;
              ownAction = true;
              return () => { ownAction = before; };
            },
          });
          slots.set(c.id, slot);
          list.appendChild(h('div', { class: 'choice', style: { cursor: 'default' }, 'data-focus-key': `dl:${c.id}` },
            h('span', { class: 'choice-text' }, h('div', { class: 'hw-name' }, c.name),
              h('div', { class: 'row-desc' }, c.description),
              metaLine({ sizeBytes: c.sizeBytes, fit: c.fit, fitText: c.fitText }, { cls: 'model-meta' }),
              slot.note),
            slot.el));
        }
        body.appendChild(list);
      }
    }
    next.addEventListener('click', async () => {
      next.disabled = true;
      ownAction = true; // from here on this page finishes setup itself
      try {
        if (state.status?.model?.id !== chosen) await api.post('/api/models/select', { id: chosen });
        go(3);
      } catch (err) {
        toast(err.message, { kind: 'error' });
        next.disabled = false;
      }
    });
    // Say why Continue is off instead of leaving a dead button.
    const hint = !chosen && models && catalog ? h('p', { class: 'onboard-hint', role: 'status' }) : null;
    live = { slots, hint };
    updateModelStep();
    return frame(2, 'Choose your first model', 'A model is the “brain” Oracle runs. Bigger models are smarter but need more memory. Each one shows how well it fits this PC.',
      body, [back, hint || h('div', { class: 'grow' }), next]);
  }

  /** Step 3 follows the downloads without being redrawn. */
  function updateModelStep() {
    if (!live?.slots) return;
    const downloads = state.status?.downloads || [];
    for (const [id, slot] of live.slots) slot.update(downloads.find((d) => d.id === id));
    if (live.hint) {
      const running = downloads.find((d) => d.state === 'downloading');
      const text = running
        ? `Continue becomes available when the download finishes${running.total ? ` (${pct(downloadFraction(running))})` : ''}.`
        : 'Download a model to continue. You can add more later.';
      if (live.hint.textContent !== text) live.hint.textContent = text;
    }
  }

  // ---- step 4: done ----------------------------------------------------------------------
  function doneStep() {
    const name = (models?.models || []).find((m) => m.id === chosen)?.name || state.status?.model?.name || 'your model';
    const start = h('button', { type: 'button', class: 'btn btn-primary btn-lg', 'data-focus-key': 'next' }, 'Start chatting', icon('chevronRight', 16));
    start.addEventListener('click', () => finish());
    return frame(3, 'You’re all set', `Oracle starts with your PC and loads ${name} automatically. You can switch models any time from the model button in the message box.`,
      h('div', { class: 'hw-list' },
        pc ? hwItem('phone', 'Use Oracle on your iPhone', 'Settings → Remote access, then Connect iPhone') : null,
        hwItem('cube', 'Add more models', 'Settings → Models → Download')),
      [h('div', { class: 'grow' }), start]);
  }

  function render() {
    const views = [welcome, engineStep, modelStep, doneStep];
    // Step 2 goes through three states of different height: keep the tallest, so the button that
    // was just pressed stays under the pointer.
    if (step === 1) bodyMin = Math.max(bodyMin, stepBox.querySelector('.onboard-body')?.offsetHeight || 0);
    live = null;
    const view = views[step]();
    if (entering) view.classList.add('is-new');
    entering = false;
    const body = view.querySelector('.onboard-body');
    if (step === 1 && bodyMin && body) body.style.minHeight = `${bodyMin}px`;
    const hadFocus = stepBox.contains(document.activeElement) && document.activeElement !== document.body;
    keepFocus(stepBox, () => stepBox.replaceChildren(view));
    if (hadFocus && !stepBox.contains(document.activeElement)) {
      // The control that had focus is gone (a download became a model on this PC): the way forward.
      (stepBox.querySelector('.btn-primary:not(:disabled)') || stepBox.querySelector('button:not(:disabled)'))?.focus({ preventScroll: true });
    }
  }

  function finish() {
    destroy();
    onDone();
  }

  /** Setup was finished somewhere else: close and go to the chat. */
  function leave() {
    if (left) return;
    destroy();
    // The app first, then the message: a toast finds its place from the page it lands on.
    onDone();
    toast('Oracle is set up and ready.', { kind: 'success' });
  }

  function destroy() {
    left = true;
    clearTimeout(retryTimer);
    anim.stop();
    subs.forEach((off) => off());
  }

  // Data
  api.get('/api/hardware').then((hw) => { hardware = hw; if (step === 0) render(); }).catch(() => { hardware = {}; if (step === 0) render(); });
  const loadEngine = () => api.get('/api/engine').then((e) => { engine = e; if (step === 1 && !left) render(); }).catch(() => { if (!engine) engine = { backends: ['cpu'] }; });
  loadEngine();
  const loadModels = () => Promise.all([api.get('/api/models'), api.get('/api/catalog')]).then(([m, c]) => {
    models = m;
    catalog = c;
    if (step === 2 && !left) render();
  }).catch(() => {});
  loadModels();

  let lastEngine = '';
  const doneSeen = new Set((state.status?.downloads || []).filter((d) => d.state === 'done').map((d) => d.id));
  subs.push(on('status', () => {
    if (setupDoneElsewhere(state.status, { ownAction })) { leave(); return; }
    const es = state.status?.engine || {};
    // Redraw step 2 when the install changes state; its progress goes into the bar that is there.
    const sv = state.status?.server || {};
    if (retrying) {
      if (sv.state !== 'error') retrying.moved = true;
      // It runs, or it failed again (the same message or another).
      if (sv.state === 'running' || (sv.state === 'error' && retrying.moved)) retrying = null;
    }
    const ek = `${es.state}|${es.state === 'installing' ? '' : es.message}|${sv.state === 'error' ? sv.message : ''}|${retrying ? 'starting' : ''}`;
    if (step === 1) {
      if (ek !== lastEngine) {
        const wasInstalling = lastEngine.startsWith('installing');
        lastEngine = ek;
        render();
        // After an install ends, ask the PC again: on success for what it installed, on failure for
        // why (e.g. whether the Visual C++ runtime is missing).
        if (wasInstalling && es.state !== 'installing') loadEngine();
      } else if (es.state === 'installing' && live?.install) {
        const msg = es.message || 'Installing llama.cpp…';
        if (live.install.msg.textContent !== msg) live.install.msg.textContent = msg;
        live.install.percent.textContent = pct(es.progress);
        setProgress(live.install.bar, es.progress);
      }
    } else {
      lastEngine = ek;
    }
    const downloads = state.status?.downloads || [];
    const fresh = downloads.filter((d) => d.state === 'done' && !doneSeen.has(d.id));
    for (const d of fresh) doneSeen.add(d.id);
    if (step === 2) updateModelStep();
    if (fresh.length) loadModels(); // a model arrived: the list of models on this PC changes
  }));
  render();

  return { destroy };
}
