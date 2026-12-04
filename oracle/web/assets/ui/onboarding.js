// First-run setup: (1) welcome + detected hardware, (2) install llama.cpp, (3) pick a model,
// (4) done. Card-less, centred, over the faint background animation.
//
// Setup closes by itself (into the chat) when the server says it is done (Status.firstRun turns
// false) and this page didn't do it: setup was finished from the tray or another tab, or a model
// became ready. On a paired device llama.cpp can't be installed (the PC refuses it), so step 2
// waits for the PC instead of offering the Install button.
import { api } from '../api.js';
import { h, icon, mark, fmtGB, progressBar, setProgress, pct, metaLine, iconButton } from './dom.js';
import { state, on } from './store.js';
import { startRain } from '../rain.js';
import { toast } from './toasts.js';
import { onPC, setupDoneElsewhere } from './access.js';

const BACKEND_INFO = {
  cuda: ['CUDA', 'Fastest on NVIDIA graphics cards'],
  vulkan: ['Vulkan', 'Works on most graphics cards (NVIDIA, AMD, Intel)'],
  hip: ['ROCm', 'For AMD Radeon graphics cards'],
  sycl: ['SYCL', 'For Intel Arc graphics cards'],
  cpu: ['Processor only', 'Works on every PC, but slower'],
};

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
  // True once this page started an install or a download: then reaching "set up" is this page's own
  // doing, and its steps carry on instead of closing.
  let ownAction = false;
  let left = false;
  const pc = onPC(state.auth);
  const subs = [];

  let entering = true; // animate a step only when it first appears, not on progress updates
  const go = (n) => {
    step = n;
    entering = true;
    render();
    requestAnimationFrame(() => stepBox.querySelector('.btn-primary:not(:disabled)')?.focus({ preventScroll: true }));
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
    const next = h('button', { type: 'button', class: 'btn btn-primary btn-lg' }, 'Get started', icon('chevronRight', 16));
    next.addEventListener('click', () => go(1));
    return frame(0, 'Welcome to Oracle', 'Oracle runs AI models privately on this PC. Nothing you type leaves your computer. Setup takes a few minutes.',
      h('div', {}, h('div', { class: 'section-label', style: { marginTop: '0', marginBottom: '8px' } }, 'Your PC'), list), [h('div', { class: 'grow' }), next]);
  }

  // ---- step 2: llama.cpp -----------------------------------------------------------------
  function engineStep() {
    const es = state.status?.engine || {};
    const back = h('button', { type: 'button', class: 'btn btn-ghost btn-lg' }, 'Back');
    back.addEventListener('click', () => go(0));
    if (es.state === 'ready') {
      const next = h('button', { type: 'button', class: 'btn btn-primary btn-lg' }, 'Continue', icon('chevronRight', 16));
      next.addEventListener('click', () => go(2));
      const label = BACKEND_INFO[es.backend]?.[0] || es.backend || '';
      return frame(1, 'The AI engine is ready', 'Oracle uses llama.cpp, a free and open-source engine, to run models on your PC.',
        h('div', { class: 'install-done' }, icon('check', 18), h('span', {}, `llama.cpp ${es.version || ''}${label ? ` (${label})` : ''} is installed.`)),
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
          es.state === 'error' && es.message ? h('div', { class: 'form-error', role: 'alert' }, icon('alert', 16), h('span', {}, es.message)) : null),
        [back, h('p', { class: 'onboard-hint', role: 'status' }, 'This page moves on by itself once it’s installed.')]);
    }
    let body;
    if (installing) {
      body = h('div', { class: 'install-status' },
        h('div', { class: 'row-text' }, h('span', {}, es.message || 'Installing llama.cpp…'), h('span', { class: 'tnum' }, pct(es.progress))),
        progressBar(es.progress, 'thick'));
    } else if (!engine) {
      body = h('div', { class: 'choice-list' }, ...[0, 1].map(() => h('div', { class: 'choice' }, h('div', { class: 'skeleton-line', style: { width: '50%' } }))));
    } else {
      const list = h('div', { class: 'choice-list', role: 'radiogroup', 'aria-label': 'Engine version' });
      backends.forEach((b, i) => {
        const [label, desc] = BACKEND_INFO[b] || [b, ''];
        const choice = h('button', { type: 'button', class: 'choice', role: 'radio', 'aria-checked': String(b === backend) },
          h('span', { class: 'choice-radio' }),
          h('span', { class: 'choice-text' }, h('div', { class: 'hw-name' }, label), h('div', { class: 'row-desc' }, desc)),
          i === 0 ? h('span', { class: 'badge accent' }, 'Recommended') : null);
        choice.addEventListener('click', () => { backend = b; render(); });
        list.appendChild(choice);
      });
      body = h('div', { style: { display: 'flex', flexDirection: 'column', gap: '12px' } }, list,
        installError || es.state === 'error' ? h('div', { class: 'form-error', role: 'alert' }, icon('alert', 16), h('span', {}, installError || es.message || "llama.cpp couldn't be installed.")) : null);
    }
    const install = h('button', { type: 'button', class: 'btn btn-primary btn-lg', disabled: installing || !engine },
      installing ? [h('span', { class: 'spinner', 'aria-hidden': 'true' }), 'Installing…'] : (installError || es.state === 'error' ? 'Try again' : 'Install llama.cpp'));
    install.addEventListener('click', async () => {
      installError = '';
      const before = ownAction;
      ownAction = true; // before the request: the install may finish before its answer arrives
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

  // ---- step 3: model ---------------------------------------------------------------------
  function modelStep() {
    const back = h('button', { type: 'button', class: 'btn btn-ghost btn-lg' }, 'Back');
    back.addEventListener('click', () => go(1));
    const downloads = state.status?.downloads || [];
    const body = h('div', { style: { display: 'flex', flexDirection: 'column', gap: '8px' } });
    const local = (models?.models || []).filter((m) => m.usable !== false);
    if (!models || !catalog) {
      body.append(...[0, 1, 2].map(() => h('div', { class: 'choice' }, h('div', { class: 'choice-text' }, h('div', { class: 'skeleton-line', style: { width: '45%' } }), h('div', { class: 'skeleton-line', style: { width: '70%', height: '8px', marginTop: '10px' } })))));
    } else {
      if (local.length) {
        body.appendChild(h('div', { class: 'section-label', style: { marginTop: '0' } }, 'On this PC'));
        const list = h('div', { class: 'choice-list', role: 'radiogroup', 'aria-label': 'Models on this PC' });
        for (const m of local) {
          const choice = h('button', { type: 'button', class: 'choice', role: 'radio', 'aria-checked': String(m.id === chosen) },
            h('span', { class: 'choice-radio' }),
            h('span', { class: 'choice-text' }, h('div', { class: 'hw-name' }, m.name), metaLine(m, { cls: 'model-meta' })));
          choice.addEventListener('click', () => { chosen = m.id; render(); });
          list.appendChild(choice);
        }
        body.appendChild(list);
      }
      const installedNames = new Set(local.map((m) => m.name));
      // Keep the choice short: models that run on this PC, best fit first, at most four.
      const rank = { gpu: 0, partial: 1, cpu: 2 };
      const recs = catalog.filter((c) => !installedNames.has(c.name) && c.fit !== 'too-big')
        .sort((a, b) => (rank[a.fit] ?? 3) - (rank[b.fit] ?? 3)).slice(0, 4);
      if (recs.length) {
        body.appendChild(h('div', { class: 'section-label', style: { marginTop: local.length ? '16px' : '0' } }, local.length ? 'Or download another' : 'Recommended for your PC'));
        const list = h('div', { class: 'choice-list' });
        for (const c of recs) {
          const dl = downloads.find((d) => d.id === c.id && d.state === 'downloading');
          let side;
          if (dl) {
            const frac = dl.total ? dl.done / dl.total : 0;
            const cancel = iconButton('x', `Cancel download of ${c.name}`, { size: 16, cls: 'sm', tip: 'Cancel download' });
            cancel.addEventListener('click', () => api.post('/api/models/download/cancel', { id: c.id }).catch((err) => toast(err.message, { kind: 'error' })));
            side = h('div', { class: 'choice-dl' },
              h('div', { class: 'card-progress' }, h('div', { class: 'card-progress-text' }, h('span', {}, 'Downloading'), h('span', {}, pct(frac))), progressBar(frac)),
              cancel);
          } else {
            const btn = h('button', { type: 'button', class: 'btn btn-secondary btn-sm', disabled: c.fit === 'too-big' }, icon('download', 14), 'Download');
            btn.addEventListener('click', async () => {
              btn.disabled = true;
              const before = ownAction;
              ownAction = true;
              try {
                await api.post('/api/models/download', { id: c.id });
              } catch (err) { ownAction = before; toast(err.message, { kind: 'error' }); btn.disabled = false; }
            });
            side = btn;
          }
          list.appendChild(h('div', { class: 'choice', style: { cursor: 'default' } },
            h('span', { class: 'choice-text' }, h('div', { class: 'hw-name' }, c.name),
              h('div', { class: 'row-desc' }, c.description),
              metaLine({ sizeBytes: c.sizeBytes, fit: c.fit, fitText: c.fitText }, { cls: 'model-meta' })),
            side));
        }
        body.appendChild(list);
      }
    }
    if (!chosen && local.length) chosen = (local.find((m) => m.current) || local.find((m) => m.fit === 'gpu') || local[0]).id;
    const next = h('button', { type: 'button', class: 'btn btn-primary btn-lg', disabled: !chosen }, 'Continue', icon('chevronRight', 16));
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
    const downloading = downloads.some((d) => d.state === 'downloading');
    const hint = !chosen && models && catalog
      ? h('p', { class: 'onboard-hint', role: 'status' }, downloading ? 'Continue becomes available when the download finishes.' : 'Download a model to continue. You can add more later.')
      : h('div', { class: 'grow' });
    return frame(2, 'Choose your first model', 'A model is the “brain” Oracle runs. Bigger models are smarter but need more memory. Each one shows how well it fits this PC.',
      body, [back, hint, next]);
  }

  // ---- step 4: done ----------------------------------------------------------------------
  function doneStep() {
    const name = (models?.models || []).find((m) => m.id === chosen)?.name || state.status?.model?.name || 'your model';
    const start = h('button', { type: 'button', class: 'btn btn-primary btn-lg' }, 'Start chatting', icon('chevronRight', 16));
    start.addEventListener('click', () => finish());
    return frame(3, 'You’re all set', `Oracle starts with your PC and loads ${name} automatically. You can switch models any time from the model button in the message box.`,
      h('div', { class: 'hw-list' },
        pc ? hwItem('phone', 'Use Oracle on your iPhone', 'Settings → Connect iPhone') : null,
        hwItem('cube', 'Add more models', 'Settings → Models → Download')),
      [h('div', { class: 'grow' }), start]);
  }

  function render() {
    const views = [welcome, engineStep, modelStep, doneStep];
    const view = views[step]();
    if (entering) view.classList.add('is-new');
    entering = false;
    stepBox.replaceChildren(view);
  }

  function finish() {
    destroy();
    onDone();
  }

  /** Setup was finished somewhere else: close and go to the chat. */
  function leave() {
    if (left) return;
    destroy();
    toast('Oracle is set up and ready.', { kind: 'success' });
    onDone();
  }

  function destroy() {
    left = true;
    anim.stop();
    subs.forEach((off) => off());
  }

  // Data
  api.get('/api/hardware').then((hw) => { hardware = hw; if (step === 0) render(); }).catch(() => { hardware = {}; if (step === 0) render(); });
  api.get('/api/engine').then((e) => { engine = e; if (step === 1) render(); }).catch(() => { engine = { backends: ['cpu'] }; });
  const loadModels = () => Promise.all([api.get('/api/models'), api.get('/api/catalog')]).then(([m, c]) => {
    models = m;
    catalog = c;
    if (step === 2) render();
  }).catch(() => {});
  loadModels();

  let lastEngine = '';
  let lastDownloads = '';
  subs.push(on('status', () => {
    if (setupDoneElsewhere(state.status, { ownAction })) { leave(); return; }
    const es = state.status?.engine || {};
    const ek = `${es.state}|${es.progress}|${es.message}`;
    const dk = JSON.stringify((state.status?.downloads || []).map((d) => [d.id, d.state, Math.round((d.done / (d.total || 1)) * 100)]));
    if (step === 1 && ek !== lastEngine) {
      const wasInstalling = lastEngine.startsWith('installing');
      lastEngine = ek;
      const bar = stepBox.querySelector('.install-status .progress');
      if (es.state === 'installing' && bar) {
        setProgress(bar, es.progress);
        const texts = stepBox.querySelectorAll('.install-status .row-text span');
        texts[0].textContent = es.message || 'Installing llama.cpp…';
        texts[1].textContent = pct(es.progress);
      } else {
        render();
      }
      if (wasInstalling && es.state === 'ready') api.get('/api/engine').then((e) => { engine = e; });
    }
    if (step === 2 && dk !== lastDownloads) {
      const finished = lastDownloads && (state.status?.downloads || []).some((d) => d.state === 'done');
      lastDownloads = dk;
      if (finished) loadModels();
      else render();
    }
  }));
  render();

  return { destroy };
}
