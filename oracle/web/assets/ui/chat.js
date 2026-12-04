// Main column: top bar, conversation (streaming, markdown, thinking, actions), new-chat empty state
// with the greeting decode, and the composer dock.
import { api, readSSE } from '../api.js';
import { renderMarkdown } from '../markdown.js';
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

let localSeq = 0;
const localId = (p) => `local-${p}-${++localSeq}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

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
  const composer = createComposer({ onSend: send, onStop: stop, openModelPicker });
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
  let stream = null;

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

  scroller.addEventListener('scroll', () => {
    stick = isAtBottom();
    jumpBtn.hidden = stick || !state.chat?.messages?.length;
    topbar.classList.toggle('has-divider', scroller.scrollTop > 4);
  }, { passive: true });
  jumpBtn.addEventListener('click', () => {
    stick = true;
    scrollToBottom(true);
    jumpBtn.hidden = true;
  });

  function scheduleRender() {
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      renderThread();
    });
  }

  function renderThread() {
    const chat = state.chat;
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
    if (wasBottom) scrollToBottom();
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
    const notice = h('div', { hidden: true });
    const copyBtn = iconButton('copy', 'Copy reply', { size: 16, tip: 'Copy' });
    const retryBtn = iconButton('retry', 'Retry', { size: 16, tip: 'Retry' });
    const stats = h('span', { class: 'msg-stats' });
    const actions = h('div', { class: 'msg-actions', hidden: true }, copyBtn, retryBtn, stats);
    const el = h('div', { class: 'msg msg-assistant', 'data-id': m.id }, modelEl, thinking, body, notice, actions);
    const node = { el, role: 'assistant', modelEl, thinking, thinkToggle, thinkLabel, thinkBody, body, notice, actions, copyBtn, retryBtn, stats, last: {}, renderedAt: 0, msg: m };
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
    const hasThinking = !!(m.reasoning && m.reasoning.trim());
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
      if (isOpen && L.reasoning !== m.reasoning) {
        L.reasoning = m.reasoning;
        node.thinkBody.innerHTML = renderMarkdown(m.reasoning);
      }
    }
    // Body
    const now = performance.now();
    const waiting = m.pending && !m.content;
    const bodyKey = `${m.content}|${m.pending ? 1 : 0}|${waiting && !hasThinking ? modelInfo().state : ''}`;
    if (L.body !== bodyKey) {
      if (m.pending && L.body && now - node.renderedAt < 45 && m.content) {
        scheduleRender(); // throttle markdown re-rendering while streaming
      } else {
        L.body = bodyKey;
        node.renderedAt = now;
        if (waiting) {
          const loading = modelInfo().state === 'loading';
          node.body.replaceChildren(h('div', { class: 'msg-pending-dots' }, h('span', { class: 'stream-dot' }),
            loading && !hasThinking ? h('span', { class: 'msg-waiting' }, `Waiting for ${modelInfo().name} to finish loading…`) : null));
          node.body.hidden = hasThinking;
        } else {
          node.body.hidden = !m.content && !m.pending;
          node.body.innerHTML = renderMarkdown(m.content || '');
          if (m.pending) placeCaret(node.body);
        }
      }
    }
    // Error / stopped
    const err = m.error || '';
    const noticeKey = `${err}|${opts.isLast && !opts.generating ? 1 : 0}`;
    if (L.notice !== noticeKey) {
      L.notice = noticeKey;
      if (!err) {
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
    const showActions = !m.pending && !!(m.content || m.error);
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
      node.stats.textContent = bits.join(' · ');
    }
  }

  /**
   * Put the streaming dot right after the last word: descend through the last block of the reply
   * (lists, list items, quotes, task bodies) to the paragraph, item or heading that holds the text
   * being written, and append the dot there. After a code block or table it goes under the block.
   */
  function placeCaret(container) {
    const dot = h('span', { class: 'stream-dot', 'aria-hidden': 'true' });
    const lastContent = (el) => {
      let n = el.lastChild;
      while (n && n.nodeType === Node.TEXT_NODE && !n.textContent.trim()) n = n.previousSibling;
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
    target.appendChild(dot);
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

  function handleStreamEvent(chatId, ev) {
    const chat = state.chat;
    if (!chat || chat.id !== chatId || !ev || typeof ev.type !== 'string') return false;
    switch (ev.type) {
      case 'snapshot':
        if (ev.message) upsertMessage(ev.message);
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
        if (ev.reasoning) {
          if (!m._thinkStart) m._thinkStart = Date.now();
          m.reasoning = (m.reasoning || '') + ev.reasoning;
        }
        if (ev.content) {
          if (m._thinkStart && !m._thinkEnd) m._thinkEnd = Date.now();
          m.content = (m.content || '') + ev.content;
        }
        m.pending = true;
        scheduleRender();
        return false;
      }
      case 'done':
      case 'error': {
        if (ev.message) upsertMessage({ ...ev.message, pending: false });
        else {
          const m = findMsg(ev.messageId) || chat.messages.find((x) => x.pending);
          if (m) { m.pending = false; if (ev.type === 'error') m.error = ev.error || 'Something went wrong while writing the reply.'; }
        }
        chat.generating = false;
        scheduleRender();
        notify('chat');
        refreshChats();
        announce(ev.type === 'done' ? 'Reply finished.' : 'The reply stopped with an error.');
        return true;
      }
      case 'idle':
        if (chat.generating || chat.messages.some((m) => m.pending)) {
          chat.generating = false;
          reloadChat(chatId);
        }
        return true;
      default:
        return false;
    }
  }

  function connectStream(chatId) {
    stopStream();
    const ctrl = new AbortController();
    const s = { chatId, ctrl };
    stream = s;
    (async () => {
      let attempt = 0;
      while (!ctrl.signal.aborted && state.chat?.id === chatId) {
        let finished = false;
        try {
          await readSSE(`/api/chats/${encodeURIComponent(chatId)}/stream`, {
            signal: ctrl.signal,
            onOpen: () => { attempt = 0; },
            onEvent: (_name, ev) => { if (handleStreamEvent(chatId, ev)) finished = true; },
          });
        } catch (err) {
          if (err && (err.status === 404 || err.status === 401)) finished = true;
        }
        if (finished || ctrl.signal.aborted) break;
        attempt++;
        await sleep(Math.min(8000, 400 * 2 ** attempt));
      }
      if (stream === s) stream = null;
    })();
  }

  async function reloadChat(chatId) {
    try {
      const chat = await api.get(`/api/chats/${encodeURIComponent(chatId)}`);
      if (state.chat?.id !== chatId) return;
      set({ chat });
      scheduleRender();
      if (chat.generating) connectStream(chatId);
    } catch { /* keep what we have */ }
  }

  async function openChat(id, force = false) {
    if (!force && state.chat?.id === id) {
      renderMode();
      renderTopbar();
      if (state.chat.generating && !stream) connectStream(id);
      return;
    }
    stopStream();
    nodes.clear();
    clear(thread);
    stick = true;
    set({ chat: null, chatStatus: 'loading', chatError: '' });
    renderMode();
    renderThread();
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
  }

  function openNew() {
    stopStream();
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
    let chat = state.chat;
    stick = true;
    if (!chat) {
      // Create the chat first, then switch the URL to it.
      try {
        chat = await api.post('/api/chats', { title: '', systemPrompt: '' });
      } catch (err) {
        toast(err.message, { kind: 'error' });
        composer.restore(content);
        return;
      }
      chat.messages = [];
      set({ chat, chatStatus: 'ready' });
      navigate(`#/chat/${chat.id}`);
    }
    const userMsg = { id: localId('u'), role: 'user', content, images, createdAt: new Date().toISOString(), _local: true };
    const placeholder = { id: localId('a'), role: 'assistant', content: '', reasoning: '', pending: true, _local: true, modelName: modelInfo().name };
    chat.messages.push(userMsg, placeholder);
    chat.generating = true;
    notify('chat');
    renderMode();
    renderThread();
    scrollToBottom();
    try {
      const res = await api.post(`/api/chats/${encodeURIComponent(chat.id)}/send`, { content, images });
      if (state.chat?.id !== chat.id) return;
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
      refreshChats();
      connectStream(chat.id);
    } catch (err) {
      if (state.chat?.id !== chat.id) return;
      chat.messages = chat.messages.filter((m) => m !== userMsg && m !== placeholder);
      chat.generating = err.status === 409;
      notify('chat');
      scheduleRender();
      composer.restore(content);
      toast(err.message, { kind: 'error' });
      if (err.status === 409) connectStream(chat.id);
    }
  }

  async function stop() {
    const chat = state.chat;
    if (!chat || !chat.generating) return;
    try {
      await api.post(`/api/chats/${encodeURIComponent(chat.id)}/stop`, {});
    } catch (err) {
      toast(err.message, { kind: 'error' });
    }
  }

  async function regenerate() {
    const chat = state.chat;
    if (!chat || chat.generating) return;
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
    notify('chat');
    renderThread();
    try {
      const res = await api.post(`/api/chats/${encodeURIComponent(chat.id)}/regenerate`, {});
      if (res.assistantId) {
        const node = nodes.get(placeholder.id);
        if (node) { nodes.delete(placeholder.id); nodes.set(res.assistantId, node); }
        placeholder.id = res.assistantId;
        delete placeholder._local;
      }
      connectStream(chat.id);
    } catch (err) {
      chat.messages = chat.messages.filter((m) => m !== placeholder);
      if (removed) chat.messages.push(removed);
      chat.generating = false;
      notify('chat');
      renderThread();
      toast(err.message, { kind: 'error' });
    }
  }

  /** Called when the app returns to the foreground or the network comes back. */
  function resume() {
    const chat = state.chat;
    if (chat && state.route.name === 'chat') {
      if (chat.generating && !stream) connectStream(chat.id);
      else if (!chat.generating) {
        // Pick up replies written while we were away (e.g. on another device).
        api.get(`/api/chats/${encodeURIComponent(chat.id)}`).then((fresh) => {
          if (state.chat?.id !== fresh.id || state.chat.generating) return;
          if ((fresh.messages || []).length !== chat.messages.length || fresh.generating) {
            set({ chat: fresh });
            renderThread();
            if (fresh.generating) connectStream(fresh.id);
          }
        }).catch(() => {});
      }
    }
  }

  // ---- subscriptions ---------------------------------------------------------------------
  on('chat route sidebarCollapsed connection auth', renderTopbar);
  on('connection', renderBanner);
  on('chat chatStatus', () => scheduleRender());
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
