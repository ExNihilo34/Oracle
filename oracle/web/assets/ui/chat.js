// Main column: top bar, conversation (streaming, markdown, thinking, actions), new-chat empty state
// with the greeting decode, and the composer dock.
import { api, readSSE } from '../api.js';
import { renderMarkdown, renderMarkdownBlocks, normalizeMarkdown } from '../markdown.js';
import { PACE, newReveal, feedReveal, revealStep, revealAll } from './typewriter.js';
import { h, icon, mark, iconButton, clear, fmtNumber, greetingFor, kbd, copyText, announce, isIOS, isStandalone, isPhone, reducedMotion, storage } from './dom.js';
import { state, set, on, notify, navigate } from './store.js';
import { openMenu } from './overlay.js';
import { toast } from './toasts.js';
import { createComposer, modelInfo } from './composer.js';
import { chatTitle, setStarred, renameChat, deleteChat, refreshChats } from './chatops.js';

const SUGGESTIONS = [
  { icon: 'book', label: 'Explain a concept', text: 'Explain this concept in simple terms: ' },
  { icon: 'code', label: 'Write code', text: 'Write code that ' },
  { icon: 'fileText', label: 'Summarize text', text: 'Summarize this text:\n\n' },
  { icon: 'lightbulb', label: 'Brainstorm ideas', text: 'Brainstorm ideas for ' },
];

const FRIENDLY_ERRORS = {
  Interrupted: 'This reply was interrupted before it finished.',
};

// Shown under a reply the PC marks "truncated": the model ran out of room in the middle of it.
const CUT_OFF_NOTE = 'This reply was cut off because the chat reached the model’s context size. Start a new chat or raise the context size in the model’s settings.';

// The PC sends something on a chat stream at least every 20 s (a ping when nothing else). Silence for
// this long means the connection died without saying so (the phone changed networks, the PC slept).
const STREAM_IDLE_MS = 50000;

let localSeq = 0;
const localId = (p) => `local-${p}-${++localSeq}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const blockTpl = document.createElement('template');
/** The element for one block of rendered Markdown (markup from markdown.js only). */
function blockElement(html) {
  blockTpl.innerHTML = html;
  return blockTpl.content.firstElementChild;
}

/**
 * Makes `old` the same as `fresh` while keeping every node that didn't change: text that grew has
 * the new letters added to its text node, so a selection in the reply survives and nothing that
 * stayed the same is laid out again. `caret` (the streaming dot) is not part of the text: it is
 * left where it is.
 */
function patch(old, fresh, caret) {
  for (const a of [...old.attributes]) if (!fresh.hasAttribute(a.name)) old.removeAttribute(a.name);
  for (const a of fresh.attributes) if (old.getAttribute(a.name) !== a.value) old.setAttribute(a.name, a.value);
  let o = old.firstChild;
  let f = fresh.firstChild;
  while (f) {
    const nextF = f.nextSibling;
    if (o === caret && o) o = o.nextSibling;
    if (!o) {
      old.insertBefore(f, caret && caret.parentNode === old ? caret : null);
    } else if (o.nodeType !== f.nodeType || o.nodeName !== f.nodeName) {
      const nextO = o.nextSibling;
      old.replaceChild(f, o);
      o = nextO;
    } else {
      if (o.nodeType === Node.TEXT_NODE) {
        if (f.data.startsWith(o.data)) {
          if (f.data.length > o.data.length) o.appendData(f.data.slice(o.data.length));
        } else o.data = f.data;
      } else if (o.nodeType === Node.ELEMENT_NODE && !o.isEqualNode(f)) {
        patch(o, f, caret);
      }
      o = o.nextSibling;
    }
    f = nextF;
  }
  while (o) {
    const nextO = o.nextSibling;
    if (o !== caret) old.removeChild(o);
    o = nextO;
  }
}

export function createMain({ openModelPicker, toggleSidebar, openDrawer, pairTip }) {
  // ---- top bar ---------------------------------------------------------------------------
  const menuBtn = iconButton('menu', 'Open chats', { cls: 'only-phone', onClick: () => openDrawer() });
  const expandBtn = iconButton('sidebar', 'Open sidebar', { cls: 'only-desktop', kbd: kbd('mod', 'B'), onClick: () => toggleSidebar() });
  const newBtnDesktop = iconButton('compose', 'New chat', { cls: 'only-desktop', kbd: kbd('mod', 'shift', 'O'), onClick: () => newChat() });
  const newBtnPhone = iconButton('compose', 'New chat', { cls: 'only-phone', onClick: () => newChat() });
  // With the sidebar collapsed, the mark stays visible at the top left (desktop).
  const topMark = h('a', { class: 'topbar-mark only-desktop', href: '#/new', 'aria-label': 'Oracle, new chat', hidden: true }, mark(18));
  const titleText = h('span', {});
  const titleBtn = h('button', { type: 'button', class: 'topbar-title', 'data-tip': 'Rename' }, titleText);
  const titleMenuBtn = iconButton('chevronDown', 'Chat options', { size: 16, cls: 'sm title-chevron', tip: 'Chat options', attrs: { 'aria-haspopup': 'menu' } });
  // Connection problems show in the banner under the top bar (one indicator, not three); this pill
  // only says that the app is being used from another device.
  const remotePill = h('span', { class: 'conn-pill only-desktop', hidden: true, 'data-tip': 'Connected to your PC from this device' }, icon('globe', 14), 'Remote');
  const topLeft = h('div', { class: 'topbar-left' }, menuBtn, topMark, expandBtn, newBtnDesktop);
  const topbar = h('header', { class: 'topbar' }, topLeft, titleBtn, titleMenuBtn, h('div', { class: 'topbar-right' }, remotePill, newBtnPhone));

  const banner = h('div', { class: 'banner', role: 'status', hidden: true });

  // ---- thread ----------------------------------------------------------------------------
  const thread = h('div', { class: 'thread', role: 'log', 'aria-label': 'Conversation' });
  const scroller = h('div', { class: 'scroller scroll' }, thread);

  // ---- empty state -----------------------------------------------------------------------
  const greetingFinal = h('span', { class: 'greeting-final' });
  const greeting = h('h1', { class: 'greeting' }, greetingFinal);
  const hero = h('div', { class: 'hero' }, mark(28), greeting);
  const chips = h('div', { class: 'chips', role: 'group', 'aria-label': 'Suggestions' });
  for (const s of SUGGESTIONS) {
    const chip = h('button', { type: 'button', class: 'chip' }, icon(s.icon, 16), s.label);
    chip.addEventListener('click', () => composer.setText(s.text));
    chips.appendChild(chip);
  }
  const foot = h('div', { class: 'empty-foot' });

  // ---- composer dock ---------------------------------------------------------------------
  const composer = createComposer({ onSend: send, onStop: stop, openModelPicker, busy: () => sending });
  const jumpBtn = h('button', { type: 'button', class: 'jump-btn', 'aria-label': 'Scroll to the latest message', 'data-tip': 'Jump to latest', hidden: true }, icon('arrowDown', 16));
  const dock = h('div', { class: 'dock' }, h('div', { class: 'dock-inner' }, jumpBtn, composer.el, composer.statusEl));

  const main = h('main', { class: 'main is-empty', id: 'main' },
    topbar, banner, scroller,
    h('div', { class: 'empty-spacer top' }), hero, dock, chips, foot, h('div', { class: 'empty-spacer bottom' }));
  composer.attachDropTarget(main);

  // ---- state for rendering ---------------------------------------------------------------
  const nodes = new Map(); // message id -> node
  const expanded = new Set(); // message ids with thinking expanded
  let stick = true;
  let renderLimit = Infinity;
  let frame = 0;
  let frameAsked = 0; // when the frame that is on its way was asked for
  let stream = null;
  // The reply that is being written out letter by letter (ui/typewriter.js), at most one:
  // { id, content, reasoning }, with a reveal for each of the two texts. null: every reply is
  // shown in full, as it arrives.
  let typing = null;
  let instant = false; // Stop was pressed: what still arrives of this reply is shown as it comes
  const afterDraw = []; // things to do once the reply is on screen in full ("Reply finished.")
  // A message (or a retry) is on its way to the PC and the reply hasn't started there yet. Until it
  // has, the PC has nothing to stop or to stream, so Stop is remembered and applied afterwards.
  let sending = false;
  let pendingStop = false;
  let opening = null; // the chat being loaded by openChat (a promise), null when none is
  let ownUntil = 0; // until then, news about the open chat in the chat list is this page's own doing

  // The conversation's scrollbar gutters (one on each side) narrow its text column; the composer
  // below has no scrollbar, so it gets the same amount as padding and both share their edges.
  const syncGutter = () => {
    if (scroller.offsetWidth > 0) main.style.setProperty('--sb-gutter', `${Math.max(0, (scroller.offsetWidth - scroller.clientWidth) / 2)}px`);
  };
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(syncGutter).observe(scroller);

  // ---- top bar rendering -----------------------------------------------------------------
  let renaming = false;
  function renderTopbar() {
    const chat = state.chat;
    const inChat = state.route.name === 'chat' && !!chat;
    const collapsed = state.sidebarCollapsed;
    expandBtn.hidden = !collapsed;
    newBtnDesktop.hidden = !collapsed;
    topMark.hidden = !collapsed;
    if (!renaming) {
      titleBtn.hidden = !inChat;
      titleMenuBtn.hidden = !inChat;
      titleText.textContent = inChat ? chatTitle(chat) : '';
    }
    const conn = state.connection;
    remotePill.hidden = !(state.auth && state.auth.local === false) || conn === 'reconnecting' || conn === 'offline';
  }

  function startRenameTitle() {
    const chat = state.chat;
    if (!chat || renaming) return;
    renaming = true;
    const input = h('input', { class: 'topbar-title-input', value: chatTitle(chat), 'aria-label': 'Chat name', maxlength: '200' });
    titleBtn.hidden = true;
    titleMenuBtn.hidden = true;
    titleBtn.after(input);
    let done = false;
    const finish = (save) => {
      if (done) return;
      done = true;
      renaming = false;
      if (save) renameChat(chat.id, input.value);
      input.remove();
      renderTopbar();
    };
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); finish(true); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); finish(false); }
    });
    input.addEventListener('blur', () => finish(true));
    input.focus();
    input.select();
  }

  function openTitleMenu(anchor) {
    const chat = state.chat;
    if (!chat) return;
    openMenu(anchor, [
      { label: chat.starred ? 'Unstar' : 'Star', icon: chat.starred ? 'starFilled' : 'star', onSelect: () => setStarred(chat.id, !chat.starred) },
      { label: 'Rename', icon: 'pencil', keepFocus: true, onSelect: () => startRenameTitle() },
      { sep: true },
      { label: 'Delete', icon: 'trash', danger: true, onSelect: () => deleteChat(chat.id) },
    ], { placement: 'bottom-start', title: chatTitle(chat) });
  }
  titleBtn.addEventListener('click', () => (isPhone() ? openTitleMenu(titleBtn) : startRenameTitle()));
  titleMenuBtn.addEventListener('click', () => openTitleMenu(titleMenuBtn));

  function renderBanner() {
    const conn = state.connection;
    banner.hidden = !(conn === 'reconnecting' || conn === 'offline');
    if (banner.hidden) return;
    banner.classList.toggle('is-offline', conn === 'offline');
    banner.replaceChildren(
      conn === 'offline' ? h('span', { class: 'dot err' }) : h('span', { class: 'spinner', 'aria-hidden': 'true' }),
      conn === 'offline' ? "Can't reach Oracle on your PC. Retrying…" : 'Reconnecting…');
  }

  // ---- empty state -----------------------------------------------------------------------
  let decodeRun = 0;
  function decodeGreeting() {
    const text = greetingFor(state.settings?.userName);
    greetingFinal.textContent = text;
    greeting.querySelector('.greeting-scramble')?.remove();
    greetingFinal.classList.remove('is-hidden');
    if (reducedMotion()) return;
    const run = ++decodeRun;
    const layer = h('span', { class: 'greeting-scramble', 'aria-hidden': 'true' });
    greeting.appendChild(layer);
    greetingFinal.classList.add('is-hidden');
    const glyphs = '0123456789ABCDEFGHJKLMNPQRSTUVWXYZ#$%&*+=<>';
    const t0 = performance.now();
    const dur = 450;
    const tick = (now) => {
      if (run !== decodeRun) return;
      const p = Math.min(1, (now - t0) / dur);
      const resolved = Math.floor(p * text.length);
      if (p >= 1) {
        layer.remove();
        greetingFinal.classList.remove('is-hidden');
        return;
      }
      layer.textContent = text.slice(0, resolved);
      const rest = h('span', { class: 'g-glyph' });
      let s = '';
      for (let i = resolved; i < text.length; i++) s += text[i] === ' ' ? ' ' : glyphs[(Math.random() * glyphs.length) | 0];
      rest.textContent = s;
      layer.appendChild(rest);
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  function renderFoot() {
    foot.replaceChildren();
    if (pairTip() && isIOS && !isStandalone() && storage('tipDismissed') !== '1') {
      const close = iconButton('x', 'Dismiss tip', { size: 14, onClick: () => { storage('tipDismissed', '1'); renderFoot(); } });
      foot.appendChild(h('div', { class: 'tip' }, icon('share', 16), h('span', {}, 'Tip: tap Share → Add to Home Screen to use Oracle like an app.'), close));
    } else {
      foot.append(icon('lock', 12), 'Runs privately on your PC.');
    }
  }

  function renderMode() {
    const empty = state.route.name !== 'chat' && !state.chat;
    const wasEmpty = main.classList.contains('is-empty');
    main.classList.toggle('is-empty', empty);
    // The message box is taller on the new-chat screen: size it again for the view it is in now.
    if (empty !== wasEmpty) composer.autosize();
    if (empty && !wasEmpty) {
      decodeGreeting();
      renderFoot();
    }
    jumpBtn.hidden = true;
  }

  // ---- thread rendering ------------------------------------------------------------------
  function isAtBottom() {
    return scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 48;
  }

  function scrollToBottom(smooth = false) {
    scroller.scrollTo({ top: scroller.scrollHeight, behavior: smooth && !reducedMotion() ? 'smooth' : 'auto' });
  }

  // While the reader's own scrolling upwards is under way (a wheel, a finger, the scrollbar, the
  // keyboard: a few pixels per frame), the page doesn't pull back to the end between two of its
  // steps: a reply that is typed out is drawn on every frame. Where the scrolling ends decides, as
  // ever: within 48 px of the end the page follows the reply again. (At the very end the position
  // also goes down when the reply gets shorter; that is not the reader.)
  let lastTop = 0;
  let handsOffUntil = 0;
  scroller.addEventListener('scroll', () => {
    const top = scroller.scrollTop;
    if (top < lastTop - 1 && scroller.scrollHeight - top - scroller.clientHeight >= 1) handsOffUntil = performance.now() + 250;
    lastTop = top;
    stick = isAtBottom();
    jumpBtn.hidden = stick || !state.chat?.messages?.length;
    topbar.classList.toggle('has-divider', scroller.scrollTop > 4);
  }, { passive: true });
  jumpBtn.addEventListener('click', () => {
    stick = true;
    scrollToBottom(true);
    jumpBtn.hidden = true;
  });

  /** Draw on the next frame: at most once per frame, however many events ask for it. */
  function scheduleRender() {
    if (frame) return;
    frameAsked = performance.now();
    frame = requestAnimationFrame((now) => {
      frame = 0;
      // A frame that comes late (the tab was in the background, the window was covered): what
      // arrived in the meantime is shown at once, not played back.
      if (now - frameAsked > PACE.STALL_MS) endTyping();
      const more = stepTyping(now);
      renderThread();
      if (!typing) for (const fn of afterDraw.splice(0)) fn();
      if (more) scheduleRender();
    });
  }

  // ---- the reveal ------------------------------------------------------------------------
  // New text of the reply that is being written goes on screen letter by letter, at an even pace
  // that follows the model (ui/typewriter.js has the rules). Only text that arrives while the
  // page watches is typed out. Shown at once: what a chat already holds when it is opened or
  // reconnects (the PC's snapshot), everything when Stop is pressed, under "reduce motion", in a
  // background tab, and when the page falls far behind.

  /** Show everything of the reply at once, from the next draw on. */
  function endTyping() {
    typing = null;
  }

  /** The reveal for new text of reply m, or null when text is shown as it comes. now: performance.now(). */
  function typingFor(m, now) {
    if (instant || reducedMotion() || document.hidden) {
      endTyping();
      return null;
    }
    // (Everything m holds at this point is on screen already.)
    if (!typing || typing.id !== m.id) typing = { id: m.id, content: newReveal(m.content || '', now), reasoning: newReveal(m.reasoning || '', now) };
    return typing;
  }

  /** One frame of the reveal. Returns true while there is more to show without waiting for new text. */
  function stepTyping(now) {
    const t = typing;
    if (!t) return false;
    const m = findMsg(t.id);
    if (!m || reducedMotion() || document.hidden) {
      endTyping();
      return false;
    }
    const ended = !m.pending;
    const content = m.content || '';
    const reasoning = m.reasoning || '';
    // The thinking is only drawn while its section is open: closed, there is nothing to type out.
    let more = false;
    if (expanded.has(m.id)) more = revealStep(t.reasoning, reasoning, now, ended || !!content);
    else revealAll(t.reasoning, reasoning);
    more = revealStep(t.content, content, now, ended) || more;
    if (ended && t.content.shown >= content.length && t.reasoning.shown >= reasoning.length) endTyping();
    return more;
  }

  /** Run fn when the reply is on screen in full (at once when nothing is being typed out). */
  function whenShown(fn) {
    if (!typing || document.hidden) fn();
    else afterDraw.push(fn);
  }

  /** Screen readers wait with reading the conversation while a reply is being written into it. */
  function setBusy(busy) {
    if (busy) thread.setAttribute('aria-busy', 'true');
    else thread.removeAttribute('aria-busy');
  }

  function renderThread() {
    const chat = state.chat;
    setBusy(!!chat && (!!chat.generating || !!typing));
    if (state.chatStatus === 'loading' && !chat) {
      nodes.clear();
      thread.replaceChildren(h('div', { class: 'thread-loading', 'aria-label': 'Loading chat' },
        h('div', { class: 'skeleton-block', style: { alignSelf: 'flex-end', width: '46%', height: '44px', borderRadius: '18px' } }),
        h('div', {}, h('div', { class: 'skeleton-line', style: { width: '92%' } }), h('div', { class: 'skeleton-line', style: { width: '84%', marginTop: '12px' } }), h('div', { class: 'skeleton-line', style: { width: '58%', marginTop: '12px' } }))));
      return;
    }
    if (state.chatStatus === 'error') {
      nodes.clear();
      const back = h('button', { type: 'button', class: 'btn btn-secondary' }, 'Start a new chat');
      back.addEventListener('click', () => newChat());
      const retry = h('button', { type: 'button', class: 'btn btn-ghost' }, icon('retry', 16), 'Try again');
      retry.addEventListener('click', () => openChat(state.route.id, true));
      thread.replaceChildren(h('div', { class: 'thread-error' }, icon('alert', 24), h('h2', {}, "This chat couldn't be opened"), h('p', {}, state.chatError), h('div', { style: { display: 'flex', gap: '8px', marginTop: '8px' } }, retry, back)));
      return;
    }
    if (!chat) {
      if (thread.firstChild) { nodes.clear(); clear(thread); }
      return;
    }
    const wasBottom = stick;
    const all = (chat.messages || []).filter((m) => m.role === 'user' || m.role === 'assistant');
    const msgs = Number.isFinite(renderLimit) ? all.slice(-renderLimit) : all;
    const lastAssistant = [...all].reverse().find((m) => m.role === 'assistant');
    let prevModel = null;
    const offset = all.length - msgs.length;
    for (let i = 0; i < offset; i++) if (all[i].role === 'assistant' && all[i].modelName) prevModel = all[i].modelName;
    const wanted = [];
    msgs.forEach((m, i) => {
      let node = nodes.get(m.id);
      if (!node || node.role !== m.role) {
        node = m.role === 'user' ? userNode(m) : assistantNode(m);
        nodes.set(m.id, node);
      }
      if (m.role === 'assistant') {
        const showModel = !!(prevModel && m.modelName && m.modelName !== prevModel);
        if (m.modelName) prevModel = m.modelName;
        updateAssistant(node, m, { showModel, isLast: m === lastAssistant && i === msgs.length - 1, generating: !!chat.generating });
      } else {
        updateUser(node, m);
      }
      wanted.push(node.el);
    });
    // Reconcile DOM order.
    const keep = new Set(wanted);
    for (const [id, node] of nodes) if (!keep.has(node.el)) { node.el.remove(); nodes.delete(id); }
    let ref = thread.firstChild;
    if (ref && !keep.has(ref)) { clear(thread); ref = null; }
    for (const el of wanted) {
      if (el === ref) { ref = ref.nextSibling; continue; }
      thread.insertBefore(el, ref);
    }
    if (wasBottom && performance.now() >= handsOffUntil) scrollToBottom();
    if (Number.isFinite(renderLimit)) {
      renderLimit = Infinity;
      requestAnimationFrame(() => renderThread());
    }
  }

  function userNode(m) {
    const el = h('div', { class: 'msg msg-user', 'data-id': m.id });
    return { el, role: 'user', sig: '' };
  }

  function updateUser(node, m) {
    const sig = `${m.content}|${(m.images || []).length}`;
    if (node.sig === sig) return;
    node.sig = sig;
    node.el.dataset.id = m.id;
    node.el.replaceChildren();
    if (m.images && m.images.length) {
      const imgs = h('div', { class: 'msg-images' });
      m.images.forEach((src, i) => {
        if (typeof src === 'string' && src.startsWith('data:image/')) imgs.appendChild(h('img', { src, alt: `Image ${i + 1}`, loading: 'lazy', decoding: 'async' }));
      });
      node.el.appendChild(imgs);
    }
    if (m.content) node.el.appendChild(h('div', { class: 'bubble' }, m.content));
  }

  function assistantNode(m) {
    const modelEl = h('div', { class: 'msg-model', hidden: true });
    const thinkLabel = h('span', { class: 'thinking-label' });
    const thinkToggle = h('button', { type: 'button', class: 'thinking-toggle', 'aria-expanded': 'false' }, icon('clock', 16), thinkLabel, icon('chevronRight', 14, 'chev'));
    const thinkBody = h('div', { class: 'thinking-body md', hidden: true });
    const thinking = h('div', { class: 'thinking', hidden: true }, thinkToggle, thinkBody);
    const body = h('div', { class: 'md msg-body' });
    const dot = h('span', { class: 'stream-dot', 'aria-hidden': 'true' });
    const notice = h('div', { hidden: true });
    const copyBtn = iconButton('copy', 'Copy reply', { size: 16, tip: 'Copy' });
    const retryBtn = iconButton('retry', 'Retry', { size: 16, tip: 'Retry' });
    const stats = h('span', { class: 'msg-stats' });
    const actions = h('div', { class: 'msg-actions', hidden: true }, copyBtn, retryBtn, stats);
    const el = h('div', { class: 'msg msg-assistant', 'data-id': m.id }, modelEl, thinking, body, notice, actions);
    const node = { el, role: 'assistant', modelEl, thinking, thinkToggle, thinkLabel, thinkBody, body, dot, notice, actions, copyBtn, retryBtn, stats, last: {}, md: null, thinkMd: null, msg: m };
    thinkToggle.addEventListener('click', () => {
      const id = node.msg.id;
      if (expanded.has(id)) expanded.delete(id);
      else expanded.add(id);
      node.last.expanded = null;
      updateAssistant(node, node.msg, node.opts);
    });
    copyBtn.addEventListener('click', async () => {
      const ok = await copyText(node.msg.content || '');
      if (ok) {
        copyBtn.replaceChildren(icon('check', 16));
        copyBtn.dataset.tip = 'Copied';
        setTimeout(() => { copyBtn.replaceChildren(icon('copy', 16)); copyBtn.dataset.tip = 'Copy'; }, 1500);
      } else toast("Couldn't copy. Select the text and copy it instead.", { kind: 'error' });
    });
    retryBtn.addEventListener('click', () => regenerate());
    return node;
  }

  /** Render markdown into el. Text the renderer can't handle is shown as plain text, so one odd reply never hides the chat. */
  function setMarkdown(el, text) {
    try {
      el.innerHTML = renderMarkdown(text);
      el.classList.remove('is-plain');
    } catch (err) {
      console.warn('markdown failed', err);
      el.textContent = text;
      el.classList.add('is-plain');
    }
  }

  /**
   * Draws `text` as Markdown in el. live: the text is still being written. Then it is drawn block
   * by block (markdown.js, renderMarkdownBlocks): blocks that no later text can change are left
   * alone, and of the others only what is different is touched (patch), so a long reply costs no
   * more per frame than a short one, and a selection in it survives. st is what the last call for
   * this el returned; returns the same for the next call (null once the text is final).
   */
  function drawMarkdown(el, st, text, live, caret = null) {
    if (!st && !live) {
      setMarkdown(el, text);
      return null;
    }
    try {
      const src = normalizeMarkdown(text);
      if (!st || st.src === null || !src.startsWith(st.src)) {
        // New, or not the text from before with more at its end: start over.
        el.replaceChildren();
        el.classList.remove('is-plain');
        st = { src: '', at: 0, kept: [], anchor: null, tail: [] };
      }
      st.src = src;
      // st.at: where in src the first block that can still change starts. kept: the HTML of the
      // settled blocks before it; anchor: the last of their elements; tail: the others ({ html, el }).
      const { blocks, settled } = renderMarkdownBlocks(src.slice(st.at), { open: live });
      let ref = st.anchor;
      blocks.forEach((b, k) => {
        const old = st.tail[k];
        if (!old) {
          const fresh = blockElement(b.html);
          el.insertBefore(fresh, ref ? ref.nextSibling : el.firstChild);
          st.tail[k] = { html: b.html, el: fresh };
        } else if (old.html !== b.html) {
          const fresh = blockElement(b.html);
          if (fresh.nodeName === old.el.nodeName) patch(old.el, fresh, caret);
          else {
            old.el.replaceWith(fresh);
            old.el = fresh;
          }
          old.html = b.html;
        }
        ref = st.tail[k].el;
      });
      for (const gone of st.tail.splice(blocks.length)) gone.el.remove();
      if (live) {
        if (settled) {
          for (const done of st.tail.splice(0, settled)) {
            st.kept.push(done.html);
            st.anchor = done.el;
          }
          st.at += blocks[settled].start;
        }
        return st;
      }
      // Final: what is on screen must be exactly the ordinary rendering of the whole text.
      const whole = renderMarkdown(src);
      if (st.kept.join('') + blocks.map((b) => b.html).join('') !== whole) el.innerHTML = whole;
      return null;
    } catch (err) {
      console.warn('markdown failed', err);
      el.textContent = text;
      el.classList.add('is-plain');
      return live ? { src: null } : null;
    }
  }

  function thinkingText(m) {
    if (m.pending && !m.content) return { text: 'Thinking…', live: true };
    const ms = m.stats?.thinkingMs || (m._thinkStart && m._thinkEnd ? m._thinkEnd - m._thinkStart : 0);
    if (ms) return { text: `Thought for ${Math.max(1, Math.round(ms / 1000))} s`, live: false };
    return { text: 'Thought for a few seconds', live: false };
  }

  function updateAssistant(node, m, opts) {
    node.msg = m;
    node.opts = opts;
    const L = node.last;
    // While the reply is typed out, the first letters of it are on screen (see typing), and it
    // counts as being written until all of it is, also when the PC has finished it meanwhile.
    const t = typing && typing.id === m.id ? typing : null;
    const live = !!m.pending || !!t;
    const content = t ? (m.content || '').slice(0, t.content.shown) : m.content || '';
    const reasoning = t ? (m.reasoning || '').slice(0, t.reasoning.shown) : m.reasoning || '';
    node.el.dataset.id = m.id;
    node.el.classList.toggle('is-last', !!opts.isLast);
    // Model label
    if (L.showModel !== opts.showModel || L.modelName !== m.modelName) {
      L.showModel = opts.showModel;
      L.modelName = m.modelName;
      node.modelEl.hidden = !opts.showModel;
      node.modelEl.textContent = m.modelName || '';
    }
    // Thinking
    const hasThinking = !!m.reasoning && /\S/.test(m.reasoning);
    node.thinking.hidden = !hasThinking;
    if (hasThinking) {
      const t = thinkingText(m);
      if (L.thinkText !== t.text) {
        L.thinkText = t.text;
        node.thinkLabel.textContent = t.text;
        node.thinkLabel.classList.toggle('is-live', t.live);
      }
      const isOpen = expanded.has(m.id);
      if (L.expanded !== isOpen) {
        L.expanded = isOpen;
        node.thinkToggle.setAttribute('aria-expanded', String(isOpen));
        node.thinkBody.hidden = !isOpen;
        L.reasoning = null;
      }
      // (Still being written: while the answer hasn't started, or its last letters are on their way.)
      const thinkLive = live && (!m.content || reasoning.length < m.reasoning.length);
      if (isOpen && (L.reasoning !== reasoning || L.thinkLive !== thinkLive)) {
        L.reasoning = reasoning;
        L.thinkLive = thinkLive;
        node.thinkMd = drawMarkdown(node.thinkBody, node.thinkMd, reasoning, thinkLive);
      }
    }
    // Body
    const waiting = live && !content;
    const waitKey = waiting ? `${hasThinking ? 1 : 0}|${hasThinking ? '' : modelInfo().state}` : '';
    if (waiting) {
      if (L.wait !== waitKey) {
        L.wait = waitKey;
        L.body = null;
        node.md = null;
        const loading = modelInfo().state === 'loading';
        node.body.classList.remove('is-plain');
        node.body.replaceChildren(h('div', { class: 'msg-pending-dots' }, h('span', { class: 'stream-dot' }),
          loading && !hasThinking ? h('span', { class: 'msg-waiting' }, `Waiting for ${modelInfo().name} to finish loading…`) : null));
        node.body.hidden = hasThinking;
      }
    } else if (L.wait || L.body !== content || L.live !== live) {
      if (L.wait) node.body.replaceChildren(); // the waiting dots
      L.wait = '';
      L.body = content;
      L.live = live;
      node.body.hidden = !content && !live;
      node.md = drawMarkdown(node.body, node.md, content, live, node.dot);
      if (live) placeCaret(node.body, node.dot);
      else node.dot.remove();
    }
    // Error / stopped / cut off
    const err = live ? '' : m.error || '';
    const cutOff = !!m.truncated && !err && !live;
    const noticeKey = `${err}|${opts.isLast && !opts.generating ? 1 : 0}|${cutOff ? 1 : 0}`;
    if (L.notice !== noticeKey) {
      L.notice = noticeKey;
      node.notice.removeAttribute('role');
      if (cutOff) {
        node.notice.hidden = false;
        node.notice.className = 'msg-cutoff';
        node.notice.textContent = CUT_OFF_NOTE;
      } else if (!err) {
        node.notice.hidden = true;
        node.notice.replaceChildren();
      } else if (err === 'Stopped') {
        node.notice.hidden = false;
        node.notice.className = 'msg-stopped';
        node.notice.textContent = 'Stopped';
      } else {
        node.notice.hidden = false;
        node.notice.className = 'msg-notice';
        node.notice.setAttribute('role', 'alert');
        const kids = [icon('alert', 16), h('span', {}, FRIENDLY_ERRORS[err] || err)];
        if (opts.isLast && !opts.generating) {
          const retry = h('button', { type: 'button', class: 'btn btn-secondary btn-sm' }, icon('retry', 14), 'Retry');
          retry.addEventListener('click', () => regenerate());
          kids.push(retry);
        }
        node.notice.replaceChildren(...kids);
      }
    }
    // Actions + stats
    const showActions = !live && !!(m.content || m.error);
    node.actions.hidden = !showActions;
    if (showActions) {
      node.copyBtn.hidden = !m.content;
      // A failed reply already offers Retry in its notice: one Retry is enough.
      const noticeHasRetry = !!err && err !== 'Stopped';
      node.retryBtn.hidden = !(opts.isLast && !opts.generating) || noticeHasRetry;
      const s = m.stats;
      const bits = [];
      if (s && s.tokensPerSecond) bits.push(`${s.tokensPerSecond >= 10 ? Math.round(s.tokensPerSecond) : s.tokensPerSecond.toFixed(1)} tok/s`);
      if (s && s.completionTokens) bits.push(`${fmtNumber(s.completionTokens)} tokens`);
      if (m.modelName) bits.push(m.modelName);
      const line = bits.join(' · ');
      if (L.stats !== line) {
        L.stats = line;
        node.stats.textContent = line;
      }
    }
  }

  /**
   * Put the streaming dot right after the last word: descend through the last block of the reply
   * (lists, list items, quotes, task bodies) to the paragraph, item or heading that holds the text
   * being written, and append the dot there. After a code block or table it goes under the block.
   * The dot is one element that is only moved when its place changes, so it keeps pulsing evenly
   * while the text grows in front of it.
   */
  function placeCaret(container, dot) {
    const lastContent = (el) => {
      let n = el.lastChild;
      while (n && (n === dot || (n.nodeType === Node.TEXT_NODE && !n.textContent.trim()))) n = n.previousSibling;
      return n;
    };
    const CONTAINERS = 'ul, ol, li, blockquote, .md-task-body';
    const TEXT_BLOCKS = 'p, li, h1, h2, h3, h4, h5, h6, .md-task-body';
    let target = container;
    for (;;) {
      const n = lastContent(target);
      if (!n || n.nodeType !== Node.ELEMENT_NODE) break;
      if (n.matches(CONTAINERS) || n.matches(TEXT_BLOCKS)) { target = n; continue; }
      break;
    }
    // Inside an item whose last child is a nested list's item etc. the loop already went deeper; a
    // quote or list without text of its own falls back to the reply itself.
    if (target !== container && !target.matches(TEXT_BLOCKS)) target = container;
    if (dot.parentNode !== target || dot.nextSibling) target.appendChild(dot);
  }

  // Code block copy buttons (delegated: the markup comes from markdown.js).
  thread.addEventListener('click', async (e) => {
    const btn = e.target.closest('.md-code-copy');
    if (!btn) return;
    const code = btn.closest('.md-code')?.querySelector('pre code');
    if (!code) return;
    const ok = await copyText(code.textContent);
    if (!ok) { toast("Couldn't copy. Select the code and copy it instead.", { kind: 'error' }); return; }
    btn.classList.add('is-copied');
    btn.querySelector('span').textContent = 'Copied';
    btn.querySelector('svg').replaceWith(icon('check', 14));
    setTimeout(() => {
      if (!btn.isConnected) return;
      btn.classList.remove('is-copied');
      btn.querySelector('span').textContent = 'Copy';
      btn.querySelector('svg').replaceWith(icon('copy', 14));
    }, 1600);
  });

  // ---- chat lifecycle --------------------------------------------------------------------
  function stopStream() {
    if (stream) {
      stream.ctrl.abort();
      stream = null;
    }
  }

  function findMsg(id) {
    return state.chat?.messages?.find((m) => m.id === id);
  }

  function upsertMessage(msg) {
    const chat = state.chat;
    if (!chat) return;
    const i = chat.messages.findIndex((m) => m.id === msg.id);
    if (i >= 0) {
      const prev = chat.messages[i];
      chat.messages[i] = { ...msg, _thinkStart: prev._thinkStart, _thinkEnd: prev._thinkEnd };
      return;
    }
    // Replace the local placeholder (pending assistant without a server id).
    const j = chat.messages.findIndex((m) => m._local && m.role === msg.role && m.pending);
    if (j >= 0) {
      const old = chat.messages[j];
      const node = nodes.get(old.id);
      if (node) { nodes.delete(old.id); nodes.set(msg.id, node); }
      chat.messages[j] = msg;
    } else {
      chat.messages.push(msg);
    }
  }

  /** Refresh the chat list after something this page did to the open chat (sent, finished a reply). */
  function refreshOwn() {
    ownUntil = Date.now() + 5000;
    refreshChats();
  }

  function handleStreamEvent(chatId, ev) {
    const chat = state.chat;
    if (!chat || chat.id !== chatId || !ev || typeof ev.type !== 'string') return false;
    switch (ev.type) {
      case 'snapshot':
        if (ev.message) upsertMessage(ev.message);
        endTyping(); // what the PC has so far is shown at once; what arrives after it is typed out
        chat.generating = true;
        scheduleRender();
        notify('chat');
        return false;
      case 'delta': {
        let m = findMsg(ev.messageId);
        if (!m) {
          upsertMessage({ id: ev.messageId, role: 'assistant', content: '', reasoning: '', pending: true });
          m = findMsg(ev.messageId);
        }
        const now = performance.now();
        const t = typingFor(m, now);
        if (ev.reasoning) {
          if (!m._thinkStart) m._thinkStart = Date.now();
          m.reasoning = (m.reasoning || '') + ev.reasoning;
          if (t) feedReveal(t.reasoning, now);
        }
        if (ev.content) {
          if (m._thinkStart && !m._thinkEnd) m._thinkEnd = Date.now();
          m.content = (m.content || '') + ev.content;
          if (t) feedReveal(t.content, now);
        }
        m.pending = true;
        scheduleRender();
        return false;
      }
      case 'done':
      case 'error': {
        const was = typing && findMsg(typing.id);
        const onScreen = was ? [(was.content || '').slice(0, typing.content.shown), (was.reasoning || '').slice(0, typing.reasoning.shown)] : null;
        if (ev.message) upsertMessage({ ...ev.message, pending: false });
        else {
          const m = findMsg(ev.messageId) || chat.messages.find((x) => x.pending);
          if (m) { m.pending = false; if (ev.type === 'error') m.error = ev.error || 'Something went wrong while writing the reply.'; }
        }
        // The letters still on their way follow quickly (typewriter.js, FINISH_MS), then the reply
        // gets its final look. At once when it was stopped, or when the final text isn't what is
        // on screen with more at its end.
        const fin = typing && findMsg(typing.id);
        if (!fin || !onScreen || fin.error === 'Stopped' || !(fin.content || '').startsWith(onScreen[0]) || !(fin.reasoning || '').startsWith(onScreen[1])) endTyping();
        instant = false;
        chat.generating = false;
        scheduleRender();
        notify('chat');
        refreshOwn();
        const note = ev.type === 'done' ? 'Reply finished.' : 'The reply stopped with an error.';
        whenShown(() => announce(note));
        return true;
      }
      case 'idle':
        endTyping();
        instant = false;
        if (chat.generating || chat.messages.some((m) => m.pending)) {
          chat.generating = false;
          reloadChat(chatId);
        }
        return true;
      default:
        return false;
    }
  }

  /**
   * Follow the reply being written in a chat until it ends. Reconnects after network errors (with
   * a growing pause), at once when the connection went silent (see STREAM_IDLE_MS) and when the
   * app comes back to the foreground; each new connection starts with the reply so far.
   */
  function connectStream(chatId) {
    stopStream();
    const ctrl = new AbortController(); // ends the whole thing; each connection has its own
    const s = { chatId, ctrl, attempt: null, lastActivity: Date.now(), again: false, wake: null };
    /** Called when the app wakes up: a connection that has been quiet may be dead, so replace it. */
    s.poke = () => {
      if (Date.now() - s.lastActivity < 2000) return;
      s.again = true;
      s.attempt?.abort();
      s.wake?.();
    };
    stream = s;
    (async () => {
      let failures = 0;
      while (!ctrl.signal.aborted && state.chat?.id === chatId) {
        let finished = false;
        const attempt = new AbortController();
        const endAttempt = () => attempt.abort();
        ctrl.signal.addEventListener('abort', endAttempt);
        s.attempt = attempt;
        let watchdog = 0;
        const kick = () => {
          s.lastActivity = Date.now();
          clearTimeout(watchdog);
          watchdog = setTimeout(() => { s.again = true; attempt.abort(); }, STREAM_IDLE_MS);
        };
        kick();
        try {
          await readSSE(`/api/chats/${encodeURIComponent(chatId)}/stream`, {
            signal: attempt.signal,
            onOpen: () => { failures = 0; },
            onActivity: kick,
            onEvent: (_name, ev) => { if (handleStreamEvent(chatId, ev)) finished = true; },
          });
        } catch (err) {
          if (err && (err.status === 404 || err.status === 401)) finished = true;
        } finally {
          clearTimeout(watchdog);
          ctrl.signal.removeEventListener('abort', endAttempt);
          s.attempt = null;
        }
        if (finished || ctrl.signal.aborted) break;
        if (s.again) { s.again = false; continue; }
        failures++;
        await Promise.race([sleep(Math.min(8000, 400 * 2 ** failures)), new Promise((r) => { s.wake = r; })]);
        s.wake = null;
        s.again = false;
      }
      if (stream === s) stream = null;
    })();
  }

  async function reloadChat(chatId) {
    try {
      const chat = await api.get(`/api/chats/${encodeURIComponent(chatId)}`);
      if (state.chat?.id !== chatId || sending) return;
      chat.messages = chat.messages || [];
      set({ chat });
      scheduleRender();
      if (chat.generating) connectStream(chatId);
    } catch { /* keep what we have */ }
  }

  async function openChat(id, force = false) {
    if (!force && state.chat?.id === id) {
      renderMode();
      renderTopbar();
      // (While a message is on its way the PC has nothing to stream yet: send() connects afterwards.)
      if (state.chat.generating && !stream && !sending) connectStream(id);
      return;
    }
    stopStream();
    endTyping();
    instant = false;
    nodes.clear();
    clear(thread);
    stick = true;
    set({ chat: null, chatStatus: 'loading', chatError: '' });
    renderMode();
    renderThread();
    const load = (async () => {
      try {
        const chat = await api.get(`/api/chats/${encodeURIComponent(id)}`);
        if (state.route.name !== 'chat' || state.route.id !== id) return;
        chat.messages = chat.messages || [];
        renderLimit = chat.messages.length > 40 ? 24 : Infinity;
        set({ chat, chatStatus: 'ready' });
        renderThread();
        scrollToBottom();
        if (chat.generating) connectStream(id);
        composer.focus();
      } catch (err) {
        if (state.route.id !== id) return;
        set({ chatStatus: 'error', chatError: err.status === 404 ? 'It may have been deleted on another device.' : err.message });
        renderThread();
      }
    })();
    opening = load;
    await load;
    if (opening === load) opening = null;
  }

  function openNew() {
    stopStream();
    endTyping();
    instant = false;
    nodes.clear();
    clear(thread);
    set({ chat: null, chatStatus: 'idle', chatError: '' });
    renderMode();
    renderTopbar();
    composer.focus();
  }

  function newChat() {
    navigate('#/new');
    requestAnimationFrame(() => composer.forceFocus());
  }

  async function send({ content, images }) {
    if (sending) { composer.restore(content, images); return; }
    sending = true;
    pendingStop = false;
    instant = false;
    stick = true;
    let chat = null;
    let userMsg = null;
    let placeholder = null;
    // Nothing reached the PC: take the message off the page and put it back in the message box.
    const giveBack = (message) => {
      if (chat && state.chat === chat) {
        if (chat._draft) {
          set({ chat: null, chatStatus: 'idle' });
          renderMode();
          renderThread();
        } else {
          chat.messages = chat.messages.filter((m) => m !== userMsg && m !== placeholder);
          chat.generating = false;
          scheduleRender();
        }
      }
      composer.restore(content, images);
      if (message) toast(message, { kind: 'error' });
    };
    try {
      if (!state.chat && state.chatStatus === 'loading' && opening) {
        // The chat is still opening (a slow connection): the message belongs in it, not in a new chat.
        notify('chat');
        await opening;
        if (!state.chat) { giveBack(''); return; } // it couldn't be opened; the page says why
      }
      chat = state.chat;
      const creating = !chat;
      if (creating) {
        // Show the message at once; the chat gets its id (and its address) when the PC has made it.
        chat = { id: '', title: '', starred: false, messages: [], _draft: true };
        set({ chat, chatStatus: 'ready' });
      }
      userMsg = { id: localId('u'), role: 'user', content, images, createdAt: new Date().toISOString(), _local: true };
      placeholder = { id: localId('a'), role: 'assistant', content: '', reasoning: '', pending: true, _local: true, modelName: modelInfo().name };
      chat.messages.push(userMsg, placeholder);
      chat.generating = true;
      notify('chat');
      renderMode();
      renderThread();
      scrollToBottom();
      if (creating) {
        let created;
        try {
          created = await api.post('/api/chats', { title: '', systemPrompt: '' });
        } catch (err) {
          giveBack(err.message);
          return;
        }
        if (state.chat !== chat) { composer.restore(content, images); return; } // the owner moved on meanwhile
        Object.assign(chat, created, { messages: chat.messages, generating: true });
        delete chat._draft;
        notify('chat');
        navigate(`#/chat/${chat.id}`);
      }
      let res;
      try {
        res = await api.post(`/api/chats/${encodeURIComponent(chat.id)}/send`, { content, images });
      } catch (err) {
        if (state.chat !== chat) return;
        const busy = err.status === 409; // the PC is already writing a reply in this chat
        giveBack(err.message);
        if (busy) {
          chat.generating = true;
          sending = false;
          connectStream(chat.id);
        }
        return;
      }
      if (state.chat !== chat) return;
      // Adopt the server ids.
      const ui = chat.messages.indexOf(userMsg);
      if (ui >= 0 && res.message) {
        const node = nodes.get(userMsg.id);
        if (node) { nodes.delete(userMsg.id); nodes.set(res.message.id, node); }
        chat.messages[ui] = res.message;
      }
      if (res.assistantId) {
        const node = nodes.get(placeholder.id);
        if (node) { nodes.delete(placeholder.id); nodes.set(res.assistantId, node); }
        placeholder.id = res.assistantId;
        delete placeholder._local;
      }
      refreshOwn();
      sending = false;
      connectStream(chat.id);
      if (pendingStop) stop();
    } finally {
      sending = false;
      pendingStop = false;
      notify('chat');
    }
  }

  async function stop() {
    const chat = state.chat;
    if (!chat || !chat.generating) return;
    if (sending) {
      // The message is still on its way (pictures can take a while on a phone): the PC has nothing
      // to stop yet. Stop as soon as it has.
      pendingStop = true;
      return;
    }
    // What has arrived is shown right away, and so is what still arrives before the PC has stopped.
    instant = true;
    endTyping();
    scheduleRender();
    try {
      await api.post(`/api/chats/${encodeURIComponent(chat.id)}/stop`, {});
    } catch (err) {
      instant = false;
      toast(err.message, { kind: 'error' });
      return;
    }
    // The reply normally ends through the stream within a moment. If this page still shows it being
    // written after that, its stream has gone quiet: ask the PC where things stand.
    setTimeout(() => {
      const cur = state.chat;
      if (cur && cur.id === chat.id && cur.generating && !sending) connectStream(cur.id);
    }, 2000);
  }

  async function regenerate() {
    const chat = state.chat;
    if (!chat || chat.generating || sending) return;
    if (!modelInfo().usable) {
      openModelPicker(composer.modelBtn, { placement: 'top-end' });
      return;
    }
    const last = chat.messages[chat.messages.length - 1];
    const removed = last && last.role === 'assistant' ? chat.messages.pop() : null;
    const placeholder = { id: localId('a'), role: 'assistant', content: '', reasoning: '', pending: true, _local: true };
    chat.messages.push(placeholder);
    chat.generating = true;
    stick = true;
    sending = true;
    pendingStop = false;
    instant = false;
    // The Retry button is about to go away: keep the keyboard's place instead of dropping it.
    const hadFocus = thread.contains(document.activeElement);
    notify('chat');
    renderThread();
    if (hadFocus) composer.focus();
    try {
      const res = await api.post(`/api/chats/${encodeURIComponent(chat.id)}/regenerate`, {});
      if (state.chat !== chat) return;
      if (res.assistantId) {
        const node = nodes.get(placeholder.id);
        if (node) { nodes.delete(placeholder.id); nodes.set(res.assistantId, node); }
        placeholder.id = res.assistantId;
        delete placeholder._local;
      }
      sending = false;
      connectStream(chat.id);
      if (pendingStop) stop();
    } catch (err) {
      if (state.chat !== chat) return;
      chat.messages = chat.messages.filter((m) => m !== placeholder);
      if (removed) chat.messages.push(removed);
      chat.generating = false;
      renderThread();
      toast(err.message, { kind: 'error' });
    } finally {
      sending = false;
      pendingStop = false;
      notify('chat');
    }
  }

  /** Load the open chat again when the PC has something this page doesn't show (written from another device). */
  function catchUp() {
    const chat = state.chat;
    if (!chat || !chat.id || chat.generating || sending) return;
    api.get(`/api/chats/${encodeURIComponent(chat.id)}`).then((fresh) => {
      const cur = state.chat;
      if (!cur || cur.id !== fresh.id || cur.generating || sending) return;
      fresh.messages = fresh.messages || [];
      if (!fresh.generating && fresh.updatedAt === cur.updatedAt && fresh.messages.length === cur.messages.length) return;
      set({ chat: fresh });
      renderThread();
      if (fresh.generating) connectStream(fresh.id);
    }).catch(() => {});
  }

  /** The chat list changed: when it has news about the open chat that isn't this page's own doing, load it. */
  function noticeList() {
    const chat = state.chat;
    if (!chat || !chat.id || state.route.name !== 'chat') return;
    const summary = state.chats.find((c) => c.id === chat.id);
    if (!summary) return;
    if (chat.generating || sending || Date.now() < ownUntil) {
      if (summary.updatedAt) chat.updatedAt = summary.updatedAt; // this page is up to date with that
      return;
    }
    if (summary.generating || (summary.updatedAt && summary.updatedAt !== chat.updatedAt)) catchUp();
  }

  /** Called when the app returns to the foreground or the network comes back. */
  function resume() {
    const chat = state.chat;
    if (!chat || !chat.id || state.route.name !== 'chat' || sending) return;
    if (chat.generating) {
      if (stream) stream.poke();
      else connectStream(chat.id);
    } else {
      catchUp(); // replies written while we were away (e.g. on another device)
    }
  }

  // ---- subscriptions ---------------------------------------------------------------------
  on('chat route sidebarCollapsed connection auth', renderTopbar);
  on('connection', renderBanner);
  on('chat chatStatus', () => scheduleRender());
  on('chats', noticeList);
  on('status', () => { if (state.chat?.generating) scheduleRender(); });
  on('settings', () => {
    if (main.classList.contains('is-empty')) {
      const text = greetingFor(state.settings?.userName);
      if (greetingFinal.textContent !== text) decodeGreeting();
    }
  });
  renderTopbar();
  renderBanner();
  decodeGreeting();
  renderFoot();

  return {
    el: main,
    composer,
    openChat,
    openNew,
    newChat,
    stop,
    resume,
    get generating() { return !!state.chat?.generating; },
  };
}
