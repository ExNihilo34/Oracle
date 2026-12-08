// Composer: auto-growing message box, image attachments (button, drag & drop, paste), the "+" menu
// with the tools (ui/toolsmenu.js) and the pills of the tools that are on, model picker button,
// Send / Stop, and the status line under it (model loading, no model, load failure). Files that
// are not pictures go to onFiles (a project's files; on a chat, the "Files go into projects" dialog).
import { h, icon, iconButton, progressBar, setProgress, coarsePointer, kbd, pct } from './dom.js';
import { state, on } from './store.js';
import { toast } from './toasts.js';
import { hasTools, openToolsMenu, toolPills, TOOLS_TIP } from './toolsmenu.js';
import { effortButton } from './effortpicker.js';
import { chatLevel } from './effort.js';
import { councilButton } from './councilpicker.js';
import { chatStyle } from './council.js';
import { screenRunning, T as SCREEN_T } from './screenstate.js';
import { canQueue } from './queuestate.js';

const MAX_IMAGES = 8;
const MAX_SIDE = 1600;
const NO_VISION = "This model can't see images. Choose a model with image support to attach pictures.";

export function modelInfo() {
  const m = state.status?.model || {};
  return {
    id: m.id || '',
    name: m.name || '',
    state: m.state || '',
    progress: m.progress || 0,
    vision: !!m.vision,
    message: m.message || '',
    usable: !!m.id && m.state !== 'failed',
  };
}

/** Downscale an image file in the browser (max 1600 px) and return a data: URL. */
async function prepareImage(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error('unreadable'));
      el.src = url;
    });
    const scale = Math.min(1, MAX_SIDE / Math.max(img.naturalWidth, img.naturalHeight));
    const w = Math.max(1, Math.round(img.naturalWidth * scale));
    const hgt = Math.max(1, Math.round(img.naturalHeight * scale));
    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = hgt;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(img, 0, 0, w, hgt);
    const keepPng = /png|gif|webp/.test(file.type);
    let data = canvas.toDataURL(keepPng ? 'image/png' : 'image/jpeg', 0.86);
    if (keepPng && data.length > 3.5 * 1024 * 1024) data = canvas.toDataURL('image/jpeg', 0.86);
    return data;
  } finally {
    URL.revokeObjectURL(url);
  }
}

const isImage = (f) => !!f && typeof f.type === 'string' && f.type.startsWith('image/');

/**
 * busy(): true while a message is on its way and another can't be sent yet (see chat.js).
 * onFiles(files): files that are not pictures were dropped or pasted (left out: they are ignored).
 */
export function createComposer({ onSend, onStop, openModelPicker, busy = () => false, placeholder = 'How can I help you today?', onFiles = null, onQueue = null }) {
  let attachments = []; // {id, data, el}
  let dragDepth = 0;

  const textarea = h('textarea', {
    class: 'composer-input', rows: '1', placeholder, 'aria-label': 'Message Oracle',
    autocomplete: 'off', spellcheck: 'true', enterkeyhint: coarsePointer() ? 'enter' : 'send',
  });
  const fileInput = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp,image/gif', multiple: true, hidden: true });
  const attachBtn = iconButton('plus', 'Add images', { cls: 'attach-btn', tip: 'Add images' });
  const ring = h('span', { class: 'model-btn-ring', hidden: true });
  const modelName = h('span', { class: 'model-btn-name' });
  const modelBtn = h('button', { type: 'button', class: 'model-btn', 'aria-haspopup': 'dialog', 'aria-expanded': 'false', 'data-tip': 'Choose a model' },
    ring, modelName, icon('chevronDown', 14));
  const pills = toolPills();
  // Thinking: Auto / Off / Low / Medium / High for this chat (ui/effortpicker.js), left of the model button.
  const effort = effortButton({ openModelPicker: () => openModelPicker(modelBtn, { placement: 'top-end' }) });
  // Council: Off or one of the six styles for this chat (ui/councilpicker.js), left of Thinking.
  const council = councilButton();
  // While a reply is being written, a typed message can wait in the queue (ui/queue.js): this
  // button appears beside Stop, and Enter does the same.
  const queueBtn = h('button', { type: 'button', class: 'queue-btn', hidden: true, 'aria-label': 'Send when the reply finishes', 'data-tip': 'Send when the reply finishes', 'data-kbd': kbd('enter') }, icon('arrowUp', 18));
  const sendBtn = h('button', { type: 'submit', class: 'send-btn', 'aria-label': 'Send message', 'data-tip': 'Send message', 'data-kbd': kbd('enter') }, icon('arrowUp', 18));
  const thumbs = h('div', { class: 'attachments', hidden: true });
  const form = h('form', { class: 'composer', novalidate: true, 'aria-label': 'Message' },
    thumbs, textarea,
    h('div', { class: 'composer-bar' }, attachBtn, fileInput, h('div', { class: 'grow' }), pills.el, council.el, effort.el, modelBtn, queueBtn, sendBtn));
  const statusEl = h('div', { class: 'composer-status', 'aria-live': 'polite' });

  // ---- behaviour -------------------------------------------------------------------------

  const generating = () => !!state.chat?.generating;
  const queueing = () => generating() && !!onQueue && canQueue(state.status) && !!state.chat?.id;

  function autosize() {
    textarea.style.height = 'auto';
    const max = Math.round(window.innerHeight * 0.4);
    textarea.style.height = `${Math.min(textarea.scrollHeight, max)}px`;
  }

  function canSend() {
    const m = modelInfo();
    // While Oracle controls the PC, Send waits (design 1.4; the PC would answer 423).
    return m.usable && !screenRunning() && (textarea.value.trim().length > 0 || attachments.length > 0) && !attachments.some((a) => !a.data);
  }

  function updateButtons() {
    if (generating()) {
      sendBtn.type = 'button';
      sendBtn.classList.add('is-stop');
      sendBtn.disabled = false;
      sendBtn.replaceChildren(icon('stop', 16));
      sendBtn.setAttribute('aria-label', 'Stop writing');
      sendBtn.dataset.tip = 'Stop';
      sendBtn.dataset.kbd = 'Esc';
      queueBtn.hidden = !queueing() || !(textarea.value.trim().length > 0 || attachments.length > 0);
      queueBtn.disabled = !canSend() || busy();
      queueBtn.dataset.kbd = state.settings?.sendWithEnter === false ? kbd('mod', 'enter') : kbd('enter');
    } else {
      queueBtn.hidden = true;
      sendBtn.type = 'submit';
      sendBtn.classList.remove('is-stop');
      sendBtn.disabled = !canSend() || busy();
      sendBtn.replaceChildren(icon('arrowUp', 18));
      sendBtn.setAttribute('aria-label', 'Send message');
      sendBtn.dataset.tip = 'Send message';
      sendBtn.dataset.kbd = state.settings?.sendWithEnter === false ? kbd('mod', 'enter') : kbd('enter');
    }
    const m = modelInfo();
    if (hasTools()) {
      // The "+" opens the menu of pictures and tools (it is never greyed: the menu says what can't be used).
      attachBtn.removeAttribute('aria-disabled');
      attachBtn.setAttribute('aria-haspopup', 'menu');
      attachBtn.setAttribute('aria-label', TOOLS_TIP);
      attachBtn.dataset.tip = TOOLS_TIP;
    } else {
      attachBtn.removeAttribute('aria-haspopup');
      attachBtn.setAttribute('aria-label', 'Add images');
      attachBtn.setAttribute('aria-disabled', String(!m.vision));
      attachBtn.dataset.tip = m.vision ? 'Add images' : NO_VISION;
    }
    pills.update();
  }

  function renderModel() {
    const m = modelInfo();
    modelName.textContent = m.name || 'Choose a model';
    modelBtn.classList.toggle('is-empty', !m.id);
    modelBtn.setAttribute('aria-label', m.name ? `Model: ${m.name}. Change model` : 'Choose a model');
    if (m.state === 'loading') {
      ring.hidden = false;
      const r = 5.5;
      const c = 2 * Math.PI * r;
      ring.innerHTML = `<svg class="ring-progress" width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle class="track" cx="7" cy="7" r="${r}" fill="none" stroke-width="2"/><circle class="bar" cx="7" cy="7" r="${r}" fill="none" stroke-width="2" stroke-linecap="round" stroke-dasharray="${c.toFixed(2)}" stroke-dashoffset="${(c * (1 - m.progress)).toFixed(2)}"/></svg>`;
    } else {
      ring.hidden = true;
      ring.textContent = '';
    }
    renderStatus();
    updateButtons();
  }

  let statusKey = '';
  function renderStatus() {
    const m = modelInfo();
    const conn = state.connection;
    let key = '';
    if (m.state === 'loading') key = `loading:${m.name}`;
    else if (!m.id && state.status) key = 'none';
    else if (m.state === 'failed') key = `failed:${m.name}`;
    if (screenRunning()) key = 'screen';
    if (conn === 'offline' || conn === 'reconnecting') key = '';
    if (key !== statusKey) {
      statusKey = key;
      statusEl.replaceChildren();
      if (key.startsWith('loading')) {
        const label = h('span', { class: 'tnum' });
        statusEl.appendChild(h('div', { class: 'load-line' }, label, progressBar(m.progress, '', `Loading ${m.name}`)));
      } else if (key === 'none') {
        const pick = h('button', { type: 'button', class: 'link-btn' }, 'Choose a model');
        pick.addEventListener('click', () => openModelPicker(modelBtn, { placement: 'top-end' }));
        statusEl.append(h('span', {}, 'No model selected.'), pick);
      } else if (key === 'screen') {
        statusEl.append(h('span', { class: 'status-screen' }, SCREEN_T.sendLocked));
      } else if (key.startsWith('failed')) {
        const pick = h('button', { type: 'button', class: 'link-btn' }, 'Choose another');
        pick.addEventListener('click', () => openModelPicker(modelBtn, { placement: 'top-end' }));
        statusEl.append(h('span', { class: 'is-error' }, icon('alert', 14), `${m.name} couldn't load.`), pick);
      }
    }
    if (key.startsWith('loading')) {
      statusEl.querySelector('.tnum').textContent = `Loading ${m.name} · ${pct(m.progress)}`;
      setProgress(statusEl.querySelector('.progress'), m.progress);
    }
  }

  function submit() {
    if (busy()) return;
    if (generating()) {
      if (!queueing() || !canSend()) return;
      const content = textarea.value.replace(/\s+$/, '');
      onQueue({ content, images: attachments.map((a) => a.data), effort: chatLevel(), council: chatStyle() });
      clearDraft();
      return;
    }
    if (!modelInfo().usable) {
      openModelPicker(modelBtn, { placement: 'top-end' });
      return;
    }
    if (!canSend()) return;
    const content = textarea.value.replace(/\s+$/, '');
    const images = attachments.map((a) => a.data);
    onSend({ content, images, effort: chatLevel(), council: chatStyle() });
    clearDraft();
  }

  function clearDraft() {
    textarea.value = '';
    attachments = [];
    renderThumbs();
    autosize();
    updateButtons();
  }

  // ---- attachments -----------------------------------------------------------------------

  function renderThumbs() {
    thumbs.replaceChildren();
    thumbs.hidden = attachments.length === 0;
    attachments.forEach((a, i) => {
      const remove = h('button', { type: 'button', class: 'attachment-remove', 'aria-label': `Remove image ${i + 1}`, 'data-tip': 'Remove' }, icon('x', 14));
      remove.addEventListener('click', () => {
        attachments = attachments.filter((x) => x !== a);
        renderThumbs();
        updateButtons();
        textarea.focus();
      });
      thumbs.appendChild(h('div', { class: `attachment${a.data ? '' : ' is-loading'}` }, a.data ? h('img', { src: a.data, alt: `Attached image ${i + 1}` }) : null, remove));
    });
  }

  async function addFiles(files) {
    const others = [...files].filter((f) => !isImage(f));
    if (others.length && onFiles) onFiles(others);
    const images = [...files].filter(isImage);
    if (!images.length) return;
    if (!modelInfo().vision) {
      toast(NO_VISION, { kind: 'warning' });
      return;
    }
    const room = MAX_IMAGES - attachments.length;
    if (room <= 0) {
      toast(`You can attach up to ${MAX_IMAGES} images.`, { kind: 'warning' });
      return;
    }
    if (images.length > room) toast(`Only the first ${room} image${room === 1 ? '' : 's'} were added (up to ${MAX_IMAGES}).`, { kind: 'warning' });
    const added = images.slice(0, room).map((f) => ({ file: f, data: '' }));
    attachments.push(...added);
    renderThumbs();
    updateButtons();
    for (const a of added) {
      try {
        a.data = await prepareImage(a.file);
      } catch {
        attachments = attachments.filter((x) => x !== a);
        toast("That image couldn't be opened. Try a PNG or JPEG.", { kind: 'error' });
      }
      renderThumbs();
      updateButtons();
    }
  }

  // ---- events ----------------------------------------------------------------------------

  form.addEventListener('submit', (e) => {
    e.preventDefault();
    submit();
  });
  form.addEventListener('click', (e) => {
    if (e.target === form || e.target.classList.contains('composer-bar') || e.target.classList.contains('grow')) textarea.focus();
  });
  sendBtn.addEventListener('click', (e) => {
    if (generating()) {
      e.preventDefault();
      onStop();
    }
  });
  textarea.addEventListener('input', () => {
    autosize();
    updateButtons();
  });
  textarea.addEventListener('focus', () => form.classList.add('is-focused'));
  textarea.addEventListener('blur', () => form.classList.remove('is-focused'));
  textarea.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && generating()) {
      e.preventDefault();
      onStop();
      return;
    }
    if (e.key !== 'Enter' || e.isComposing || e.keyCode === 229) return;
    const withEnter = state.settings?.sendWithEnter !== false;
    const mod = e.ctrlKey || e.metaKey;
    if (mod || (withEnter && !e.shiftKey && !coarsePointer())) {
      e.preventDefault();
      submit();
    }
  });
  textarea.addEventListener('paste', (e) => {
    const files = [...(e.clipboardData?.files || [])].filter((f) => isImage(f) || onFiles);
    if (files.length) {
      e.preventDefault();
      addFiles(files);
    }
  });
  const choosePictures = () => {
    if (!modelInfo().vision) {
      toast(NO_VISION, { kind: 'warning' });
      return;
    }
    fileInput.click();
  };
  attachBtn.addEventListener('click', () => {
    if (hasTools()) {
      openToolsMenu(attachBtn, { onPictures: choosePictures, openModelPicker: () => openModelPicker(modelBtn, { placement: 'top-end' }) });
      return;
    }
    if (!modelInfo().vision) {
      toast(NO_VISION, { kind: 'warning' });
      return;
    }
    fileInput.click();
  });
  fileInput.addEventListener('change', () => {
    addFiles(fileInput.files || []);
    fileInput.value = '';
  });
  modelBtn.addEventListener('click', () => openModelPicker(modelBtn, { placement: 'top-end' }));
  queueBtn.addEventListener('click', () => submit());

  /** Drag & drop images anywhere on the main column. */
  function attachDropTarget(target) {
    let overlay = null;
    const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes('Files');
    // (While dragging, only the kinds of the files are known: a file that isn't a picture goes into a project.)
    const otherFiles = (e) => !!onFiles && [...(e.dataTransfer?.items || [])].some((i) => i.kind === 'file' && !i.type.startsWith('image/'));
    const hide = () => {
      dragDepth = 0;
      overlay?.remove();
      overlay = null;
    };
    target.addEventListener('dragenter', (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      dragDepth++;
      if (overlay) return;
      const ok = modelInfo().vision;
      overlay = otherFiles(e)
        ? h('div', { class: 'drop-overlay' },
          h('div', {}, icon('folder', 24), h('p', {}, 'Drop files to add them'), h('small', {}, 'Files go into projects.')))
        : h('div', { class: `drop-overlay${ok ? '' : ' is-blocked'}` },
          h('div', {}, icon(ok ? 'image' : 'alert', 24), h('p', {}, ok ? 'Drop images to add them' : "This model can't see images"),
            h('small', {}, ok ? `PNG, JPEG, WebP or GIF · up to ${MAX_IMAGES}` : 'Choose a model with image support first.')));
      target.appendChild(overlay);
    });
    target.addEventListener('dragover', (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = modelInfo().vision || otherFiles(e) ? 'copy' : 'none';
    });
    target.addEventListener('dragleave', (e) => {
      if (!hasFiles(e)) return;
      dragDepth = Math.max(0, dragDepth - 1);
      if (!dragDepth) hide();
    });
    target.addEventListener('drop', (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      hide();
      addFiles(e.dataTransfer.files);
    });
    window.addEventListener('dragend', hide);
  }

  on('status', renderModel);
  on('chat connection settings draftTools', () => { updateButtons(); renderStatus(); });
  renderModel();

  return {
    el: form,
    statusEl,
    modelBtn,
    textarea,
    attachDropTarget,
    /** Focus the message box when that is polite: not on touch screens, and never away from another text field. */
    focus() {
      const active = document.activeElement;
      if (active === textarea) return;
      if (coarsePointer()) return; // don't pop the keyboard unasked
      // Someone typing elsewhere (renaming a chat, searching) keeps the keyboard.
      if (active && (active.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName))) return;
      textarea.focus({ preventScroll: true });
    },
    forceFocus() { textarea.focus({ preventScroll: true }); },
    setText(text) {
      textarea.value = text;
      autosize();
      updateButtons();
      textarea.focus();
      textarea.setSelectionRange(text.length, text.length);
    },
    /** A message that couldn't be sent comes back: its text and its pictures, unless something new was started meanwhile. */
    restore(content, images = []) {
      if (!textarea.value && !attachments.length) {
        textarea.value = content;
        attachments = images.filter((data) => typeof data === 'string' && data).slice(0, MAX_IMAGES).map((data) => ({ data }));
        renderThumbs();
      }
      autosize();
      updateButtons();
    },
    update() { renderModel(); autosize(); },
    autosize,
  };
}
