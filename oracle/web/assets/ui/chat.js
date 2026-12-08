// Main column: top bar, conversation (streaming, markdown, thinking, actions), new-chat empty state
// with the greeting decode, and the composer dock.
import { api, readSSE } from '../api.js';
import { renderMarkdown, renderMarkdownBlocks, normalizeMarkdown } from '../markdown.js';
import { PACE, newReveal, feedReveal, revealStep, revealAll, gateAt, gateOpen } from './typewriter.js';
import { startRain, rainLevel } from '../rain.js';
import { h, icon, mark, iconButton, clear, fmtNumber, greetingFor, kbd, copyText, announce, isIOS, isStandalone, isPhone, reducedMotion, storage } from './dom.js';
import { state, set, on, notify, navigate } from './store.js';
import { openMenu } from './overlay.js';
import { toast } from './toasts.js';
import { createComposer, modelInfo } from './composer.js';
import { stepsOf, sourcesOf, noticesOf, mergeStep, mergeSources, timeline, workLabel, summaryParts, stepLine, sourceList,
  sourcesRow, fitSourcesRow, noticeList as noticeLines, decorate, allowedAddresses, guardsLinks, stepIcon } from './steps.js';
import { webState, newChatTools, resetDraftTools } from './toolsmenu.js';
import { effortBody, effortSupported, chatLevel, adoptLevel, resetDraftEffort, retryLabel, isLevel } from './effort.js';
import { councilBody, chatStyle, adoptStyle, resetDraftCouncil, recordOf, applyCouncilText, councilLive, withoutCouncil, nonCouncilSteps } from './council.js';
import { councilCard } from './councilpanel.js';
import { chatTitle, setStarred, renameChat, deleteChat, refreshChats } from './chatops.js';
import { projectsSupported, projectName } from './projectops.js';
import { openMoveDialog, filesOnChat } from './projects.js';
import { createQueue } from './queue.js';
import { queueOf, T as QUEUE_T } from './queuestate.js';
import { mountArtifactPanel } from './artifacts.js';
import { parseArtifacts, titleKey, kindOf } from './artifactparse.js';
import { kindOf as chatKind, oracleNote, canRegenerate, stateOf as threadState, T as THREAD_T } from './threadstate.js';
import { createThreadBar, noteEl, onThreadChange } from './threads.js';

const SUGGESTIONS = [
  { icon: 'book', label: 'Explain a concept', text: 'Explain this concept in simple terms: ' },
  { icon: 'code', label: 'Write code', text: 'Write code that ' },
  { icon: 'fileText', label: 'Summarize text', text: 'Summarize this text:\n\n' },
  { icon: 'lightbulb', label: 'Brainstorm ideas', text: 'Brainstorm ideas for ' },
];

const FRIENDLY_ERRORS = {
  Interrupted: 'This reply was interrupted before it finished.',
};

// The notice of a stopped screen run (design 1.4); with it, "Stopped" is not shown as well.
const SCREEN_STOPPED = 'Screen control stopped:';

// Shown under a reply the PC marks "truncated": the model ran out of room in the middle of it.
const CUT_OFF_NOTE = 'This reply was cut off because the chat reached the model’s context size. Start a new chat or raise the context size in the model’s settings.';

// The PC sends something on a chat stream at least every 20 s (a ping when nothing else). Silence for
// this long means the connection died without saying so (the phone changed networks, the PC slept).
const STREAM_IDLE_MS = 50000;

let localSeq = 0;
const localId = (p) => `local-${p}-${++localSeq}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const ARTIFACT_MD = Object.freeze({ artifacts: true }); // a reply's text: artifacts are drawn as cards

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
  // A chat in a project: "Project name / Chat title", the name links back to the project.
  const crumbLink = h('a', { class: 'topbar-project', href: '#/' });
  const crumb = h('span', { class: 'topbar-crumb', hidden: true }, crumbLink, h('span', { class: 'topbar-sep', 'aria-hidden': 'true' }, '/'));
  const topbar = h('header', { class: 'topbar' }, topLeft, crumb, titleBtn, titleMenuBtn, h('div', { class: 'topbar-right' }, remotePill, newBtnPhone));

  const banner = h('div', { class: 'banner', role: 'status', hidden: true });
  // A thread's state, checklist and question (or the project chat's threads), above the conversation.
  const threadBar = createThreadBar();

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
  const composer = createComposer({ onSend: send, onStop: stop, openModelPicker, busy: () => sending, onFiles: (files) => filesOnChat(files), onQueue: queueMessage });
  // Messages waiting to be sent after the reply (docs/API.md, "Waiting messages"), above the box.
  const queueRows = createQueue({ onSendNow: sendQueuedNow, onEdit: editQueued, onRemove: removeQueued, onLeave: () => composer.focus() });
  const jumpBtn = h('button', { type: 'button', class: 'jump-btn', 'aria-label': 'Scroll to the latest message', 'data-tip': 'Jump to latest', hidden: true }, icon('arrowDown', 16));
  const dock = h('div', { class: 'dock' }, h('div', { class: 'dock-inner' }, jumpBtn, queueRows.el, composer.el, composer.statusEl));

  // The background animation (rain.js): behind the new-chat screen and in the margins of a
  // conversation; app.css keeps it out from behind the text.
  const rainCanvas = h('canvas', { class: 'rain rain-main', 'aria-hidden': 'true' });
  let rainAnim = null;
  let rainKey = '';
  const syncRain = () => {
    const level = rainLevel(state.settings);
    if (level === rainKey) return;
    rainKey = level;
    rainAnim?.stop();
    main.dataset.rain = level;
    rainAnim = startRain(rainCanvas, { enabled: level !== 'off', level });
  };

  const main = h('main', { class: 'main is-empty', id: 'main' },
    rainCanvas, topbar, banner, threadBar.el, scroller,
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
  // Where each tool step of a reply came in: message id -> step id -> gate (typewriter.js, gateAt).
  // A step is drawn once the text and thinking that arrived before it are on screen.
  const gates = new Map();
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
    const own = inChat ? chatKind(chat) : '';
    if (!renaming) {
      titleBtn.hidden = !inChat;
      titleMenuBtn.hidden = !inChat || own === 'project-chat';
      titleText.textContent = inChat ? chatTitle(chat) : '';
      titleBtn.disabled = own === 'project-chat';
      if (own === 'project-chat') titleBtn.removeAttribute('data-tip');
      else titleBtn.dataset.tip = 'Rename';
    }
    threadBar.render(inChat ? chat : null);
    const box = composer.el.querySelector('.composer-input');
    const words = own === 'project-chat' ? THREAD_T.placeholder
      : own === 'thread' ? (threadState(chat) === 'waiting' ? 'Type your answer' : 'Write to this thread') : 'How can I help you today?';
    if (box && box.placeholder !== words) box.placeholder = words;
    const project = inChat && chat.projectId && projectsSupported() ? state.projects.find((p) => p.id === chat.projectId) : null;
    crumb.hidden = !project || renaming;
    topbar.classList.toggle('in-project', !!project);
    if (project) {
      crumbLink.textContent = projectName(project);
      crumbLink.href = `#/project/${encodeURIComponent(project.id)}`;
      crumbLink.setAttribute('aria-label', `Project: ${projectName(project)}`);
    }
    const conn = state.connection;
    remotePill.hidden = !(state.auth && state.auth.local === false) || conn === 'reconnecting' || conn === 'offline';
  }

  function startRenameTitle() {
    const chat = state.chat;
    if (!chat || renaming) return;
    renaming = true;
    crumb.hidden = true;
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
      projectsSupported() && !chatKind(chat) ? { label: 'Move to project…', icon: 'folder', onSelect: () => openMoveDialog(chat) } : null,
      { sep: true },
      { label: 'Delete', icon: 'trash', danger: true, onSelect: () => deleteChat(chat.id) },
    ].filter(Boolean), { placement: 'bottom-start', title: chatTitle(chat) });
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
    } else if (webState().on) {
      foot.append(icon('globe', 12), 'Runs on your PC. Web search is on: search words go to the internet.');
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
    const sig = `${m.content}|${(m.images || []).length}|${m.via || ''}`;
    if (node.sig === sig) return;
    node.sig = sig;
    node.el.dataset.id = m.id;
    node.el.replaceChildren();
    const note = oracleNote(m); // the task, "go on", a thread's report: Oracle's words, not the person's
    node.el.classList.toggle('msg-oracle', !!note);
    if (note) {
      node.el.appendChild(noteEl(note));
      return;
    }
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
    const thinkIcon = h('span', { class: 'thinking-icon', hidden: true });
    const thinkToggle = h('button', { type: 'button', class: 'thinking-toggle', 'aria-expanded': 'false' }, thinkIcon, thinkLabel, icon('chevronRight', 14, 'chev'));
    const thinkBody = h('div', { class: 'thinking-body md', hidden: true });
    // A reply that used tools: the same row, opened to one timeline (thinking, step, thinking, ...).
    const workBody = h('div', { class: 'work-body', hidden: true });
    const thinking = h('div', { class: 'thinking', hidden: true }, thinkToggle, thinkBody, workBody);
    const body = h('div', { class: 'md msg-body' });
    const dot = h('span', { class: 'stream-dot', 'aria-hidden': 'true' });
    const sources = h('div', { class: 'msg-sources', hidden: true });
    const notes = h('div', { hidden: true });
    const notice = h('div', { hidden: true });
    const copyBtn = iconButton('copy', 'Copy reply', { size: 16, tip: 'Copy' });
    const retryBtn = iconButton('retry', 'Retry', { size: 16, tip: 'Retry' });
    const searchBtn = h('button', { type: 'button', class: 'msg-search', hidden: true }, icon('globe', 16), 'Search the web for this');
    const stats = h('span', { class: 'msg-stats' });
    const actions = h('div', { class: 'msg-actions', hidden: true }, copyBtn, retryBtn, searchBtn, stats);
    // A reply written by a council (ui/councilpanel.js): its own row above the work row.
    const council = councilCard();
    const el = h('div', { class: 'msg msg-assistant', 'data-id': m.id }, modelEl, council.el, thinking, body, sources, notes, notice, actions);
    const node = {
      el, role: 'assistant', modelEl, council, thinking, thinkToggle, thinkIcon, thinkLabel, thinkBody, workBody, body, dot, sources, notes, notice, actions,
      copyBtn, retryBtn, searchBtn, stats, last: {}, md: null, thinkMd: null, msg: m, tl: { items: new Map(), md: null }, said: new Map(), unlinked: false,
    };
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
    searchBtn.addEventListener('click', () => regenerate({ force: 'web_search' }));
    return node;
  }

  // A window made narrower or wider: the Sources rows fold their chips again (two rows at most).
  let refitFrame = 0;
  window.addEventListener('resize', () => {
    cancelAnimationFrame(refitFrame);
    refitFrame = requestAnimationFrame(() => {
      for (const box of document.querySelectorAll('.msg-sources > .sources')) fitSourcesRow(box);
    });
  });

  /** Opens the work row of a reply at the list of all its sources ("+12 results"). */
  function openSources(node) {
    expanded.add(node.msg.id);
    node.last.expanded = null;
    updateAssistant(node, node.msg, node.opts);
    const list = node.workBody.querySelector('.step-sources');
    if (!list) return;
    list.scrollIntoView({ block: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth' });
    list.querySelector('a, button')?.focus({ preventScroll: true });
  }

  /** Render markdown into el. Text the renderer can't handle is shown as plain text, so one odd reply never hides the chat. */
  function setMarkdown(el, text, onBlock = null, mdOpts = undefined) {
    try {
      el.innerHTML = renderMarkdown(text, mdOpts);
      el.classList.remove('is-plain');
      onBlock?.(el);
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
   * onBlock(blockEl) is called for every block that was drawn or changed (and with el itself after
   * a whole redraw): the pass of ui/steps.js (citations, the live link rule) runs there.
   * mdOpts: options for markdown.js ({ artifacts: true } draws artifacts as cards).
   */
  function drawMarkdown(el, st, text, live, caret = null, onBlock = null, mdOpts = undefined) {
    if (!st && !live) {
      setMarkdown(el, text, onBlock, mdOpts);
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
      const { blocks, settled } = renderMarkdownBlocks(src.slice(st.at), { ...mdOpts, open: live });
      let ref = st.anchor;
      blocks.forEach((b, k) => {
        const old = st.tail[k];
        if (!old) {
          const fresh = blockElement(b.html);
          el.insertBefore(fresh, ref ? ref.nextSibling : el.firstChild);
          st.tail[k] = { html: b.html, el: fresh };
          onBlock?.(fresh);
        } else if (old.html !== b.html) {
          const fresh = blockElement(b.html);
          if (fresh.nodeName === old.el.nodeName) patch(old.el, fresh, caret);
          else {
            old.el.replaceWith(fresh);
            old.el = fresh;
          }
          old.html = b.html;
          onBlock?.(old.el);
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
      const whole = renderMarkdown(src, mdOpts);
      if (st.kept.join('') + blocks.map((b) => b.html).join('') !== whole) el.innerHTML = whole;
      onBlock?.(el);
      return null;
    } catch (err) {
      console.warn('markdown failed', err);
      el.textContent = text;
      el.classList.add('is-plain');
      return live ? { src: null } : null;
    }
  }

  const thinkMs = (m) => m.stats?.thinkingMs || (m._thinkStart && m._thinkEnd ? m._thinkEnd - m._thinkStart : 0);

  function thinkingText(m) {
    if (m.pending && !m.content) return { text: 'Thinking…', live: true };
    const ms = thinkMs(m);
    if (ms) return { text: `Thought for ${Math.max(1, Math.round(ms / 1000))} s`, live: false };
    return { text: 'Thought for a few seconds', live: false };
  }

  /**
   * The steps of m that are on screen. While m is being typed out, a step waits until the text and
   * thinking that arrived before it are shown (its gate, see the "step" event); then it appears at
   * once. Steps the page found already there (a chat opened, a snapshot) have no gate.
   */
  function shownSteps(m) {
    const steps = stepsOf(m);
    const t = typing && typing.id === m.id ? typing : null;
    if (!t) return steps;
    const g = gates.get(m.id);
    return steps.filter((st) => gateOpen(g?.get(st.id), t.content, t.reasoning));
  }

  /** The addresses the reply being written may link to (the live link rule), or null when it doesn't apply. */
  function linkRule(node, m) {
    const chat = state.chat;
    if (!chat || !guardsLinks(chat, m)) return null;
    const key = `${chat.messages.length}|${(m.sources || []).length}|${(chat.messages.at(-2)?.content || '').length}`;
    if (node.allowed?.key !== key) node.allowed = { key, set: allowedAddresses(chat, m.sources || []) };
    return node.allowed.set;
  }

  /** Say each step once, politely, when it starts and when it ends (never letter by letter). */
  function announceSteps(node, m, steps) {
    for (const st of steps) {
      const say = st.status === 'error' || st.status === 'refused' ? [st.title, st.error].filter(Boolean).join('. ') : st.title || '';
      const key = `${st.status}|${say}`;
      if (node.said.get(st.id) === key) continue;
      node.said.set(st.id, key);
      if (m.pending && say && st.status !== 'stopped') announce(say);
    }
  }

  /** The kind of tool the work row's icon shows: the step happening now, else the first one. */
  function rowKind(steps) {
    return (steps.find((st) => st.status === 'running' || st.status === 'waiting') || steps[0]).kind;
  }

  /** The label of the thinking or work row: a live label shimmers, a finished summary is quiet. */
  function drawRowLabel(node, label, tools, steps) {
    node.thinkLabel.classList.toggle('is-live', label.live);
    if (tools && !label.live) {
      // (Each phrase stays whole and " ·" stays with the phrase before it, so a summary too long
      // for the line wraps after a dot, never in the middle of a phrase: the only place it can
      // wrap is the plain space after the dot.)
      node.thinkLabel.replaceChildren(...summaryParts(label.text).flatMap((p, i) => [
        i ? h('span', { class: 'sep', 'aria-hidden': 'true' }, ' ·') : null,
        i ? ' ' : null,
        h('span', { class: p.failed ? 'phrase is-failed' : 'phrase' }, p.text)]).filter(Boolean));
    } else node.thinkLabel.textContent = label.text;
    // A reply without tools keeps the Thinking row as it was (no icon in front).
    node.thinkIcon.hidden = !tools;
    if (tools) {
      node.thinkIcon.replaceChildren(icon(stepIcon(rowKind(steps)), 16));
    }
  }

  /**
   * The opened work row: thinking passages and step lines in the order they happened, then (once
   * the reply is finished) every source with its number. Parts that didn't change stay as they are;
   * only the passage being written grows.
   */
  function drawTimeline(node, m, reasoning, steps, live, thinkLive) {
    const tl = node.tl;
    const items = timeline(reasoning, steps);
    const want = [];
    items.forEach((it, k) => {
      if (it.type === 'step') {
        const key = `s:${it.step.id}`;
        const sig = JSON.stringify(it.step);
        let rec = tl.items.get(key);
        if (!rec || rec.sig !== sig) {
          const el = stepLine(it.step);
          rec?.el.replaceWith(el);
          rec = { el, sig };
          tl.items.set(key, rec);
        }
        want.push(rec.el);
        return;
      }
      const key = `t:${it.start}`;
      let rec = tl.items.get(key);
      if (!rec) {
        rec = { el: h('div', { class: 'work-think md' }), text: null, md: null, live: false };
        tl.items.set(key, rec);
      }
      const passageLive = thinkLive && k === items.length - 1;
      if (rec.text !== it.text || rec.live !== passageLive) {
        rec.md = drawMarkdown(rec.el, rec.md, it.text, passageLive);
        rec.text = it.text;
        rec.live = passageLive;
      }
      want.push(rec.el);
    });
    const srcs = live ? [] : sourcesOf(m);
    if (srcs.length) {
      const sig = JSON.stringify(srcs);
      let rec = tl.items.get('sources');
      if (!rec || rec.sig !== sig) {
        const el = sourceList(srcs);
        rec?.el.replaceWith(el);
        rec = { el, sig };
        tl.items.set('sources', rec);
      }
      want.push(rec.el);
    }
    const keep = new Set(want);
    for (const [key, rec] of tl.items) if (!keep.has(rec.el)) { rec.el.remove(); tl.items.delete(key); }
    let ref = node.workBody.firstChild;
    for (const el of want) {
      if (el === ref) { ref = ref.nextSibling; continue; }
      node.workBody.insertBefore(el, ref);
    }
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
    // The council's row (a reply written by a council); its steps are left out of the work row.
    // What the seats wrote is never checked by the PC, so it follows the live link rule.
    const record = recordOf(m);
    node.council.update(m, record ? linkRule(node, m) : null);
    const deliberating = councilLive(m, record);
    // Thinking, or for a reply that used tools the work row that takes its place
    const allSteps = shownSteps(m);
    const steps = record ? nonCouncilSteps(allSteps) : allSteps;
    const tools = steps.length > 0;
    announceSteps(node, m, allSteps);
    const hasThinking = !!m.reasoning && /\S/.test(m.reasoning);
    node.thinking.hidden = !hasThinking && !tools;
    if (hasThinking || tools) {
      let label;
      if (tools) {
        const gate = gates.get(m.id)?.get(steps[steps.length - 1].id);
        const writing = gate ? content.length > gate.content : !!content;
        label = workLabel(record ? { ...m, stepsSummary: withoutCouncil(m.stepsSummary, m.steps) } : m, { live, steps, writing, thinkingMs: thinkMs(m) });
      } else label = thinkingText(m);
      const labelKey = `${tools ? 1 : 0}|${label.live ? 1 : 0}|${label.text}|${tools ? rowKind(steps) : ''}`;
      if (L.thinkText !== labelKey) {
        L.thinkText = labelKey;
        drawRowLabel(node, label, tools, steps);
      }
      const isOpen = expanded.has(m.id);
      if (L.expanded !== isOpen || L.tools !== tools) {
        L.expanded = isOpen;
        L.tools = tools;
        node.thinkToggle.setAttribute('aria-expanded', String(isOpen));
        node.thinkBody.hidden = !isOpen || tools;
        node.workBody.hidden = !isOpen || !tools;
        L.reasoning = null;
      }
      // (Still being written: while the answer hasn't started, or its last letters are on their way.)
      const thinkLive = live && (!m.content || reasoning.length < (m.reasoning || '').length);
      if (isOpen && tools) drawTimeline(node, m, reasoning, steps, live, live);
      else if (isOpen && (L.reasoning !== reasoning || L.thinkLive !== thinkLive)) {
        L.reasoning = reasoning;
        L.thinkLive = thinkLive;
        node.thinkMd = drawMarkdown(node.thinkBody, node.thinkMd, reasoning, thinkLive);
      }
    }
    // Body: drawn as Markdown, then citations become links to their sources and, while the reply
    // is being written in a chat with outside text, links the chat doesn't hold become plain text.
    const srcs = sourcesOf(m);
    const srcKey = srcs.map((x) => `${x.n}:${x.url || x.fileId || ''}`).join(' ');
    const waiting = live && !content;
    const waitKey = waiting ? `${hasThinking || tools || deliberating ? 1 : 0}|${hasThinking || tools || deliberating ? '' : modelInfo().state}` : '';
    if (!live && (node.unlinked || (L.srcKey !== undefined && L.srcKey !== srcKey))) {
      // Finished: what the PC wrote is shown as it is (a link held back while it streamed comes
      // back if the PC kept it), and citations follow the reply's final sources.
      node.unlinked = false;
      node.md = null;
      L.body = null;
    }
    L.srcKey = srcKey;
    if (waiting) {
      if (L.wait !== waitKey) {
        L.wait = waitKey;
        L.body = null;
        node.md = null;
        const loading = modelInfo().state === 'loading';
        node.body.classList.remove('is-plain');
        node.body.replaceChildren(h('div', { class: 'msg-pending-dots' }, h('span', { class: 'stream-dot' }),
          loading && !hasThinking ? h('span', { class: 'msg-waiting' }, `Waiting for ${modelInfo().name} to finish loading…`) : null));
        node.body.hidden = hasThinking || tools || deliberating;
      }
    } else if (L.wait || L.body !== content || L.live !== live) {
      if (L.wait) node.body.replaceChildren(); // the waiting dots
      L.wait = '';
      L.body = content;
      L.live = live;
      node.body.hidden = !content && !live;
      const allowed = live ? linkRule(node, m) : null;
      const onBlock = srcs.length || allowed ? (blk) => { if (decorate(blk, { sources: srcs, allowed })) node.unlinked = true; } : null;
      node.md = drawMarkdown(node.body, node.md, content, live, node.dot, onBlock, ARTIFACT_MD);
      if (live) placeCaret(node.body, node.dot);
      else node.dot.remove();
      syncArtifacts(node, m, live);
    }
    if (L.artRefs !== (m.artifacts || null)) { // (what the PC kept arrives with the reply's end)
      L.artRefs = m.artifacts || null;
      syncArtifacts(node, m, live);
    }
    // Sources and notices: with Copy and Retry, once the reply is on screen in full.
    const srcShowKey = live ? '' : JSON.stringify(srcs);
    if (L.sources !== srcShowKey) {
      L.sources = srcShowKey;
      node.sources.hidden = !srcShowKey || !srcs.length;
      if (node.sources.hidden) node.sources.replaceChildren();
      else {
        node.sources.replaceChildren(sourcesRow(srcs, { onMore: () => openSources(node) }));
        requestAnimationFrame(() => fitSourcesRow(node.sources.firstChild));
      }
    }
    const notes = live ? [] : noticesOf(m);
    const notesKey = notes.join('\n');
    if (L.notes !== notesKey) {
      L.notes = notesKey;
      node.notes.hidden = !notes.length;
      node.notes.replaceChildren(...(notes.length ? [noticeLines(notes)] : []));
    }
    // Error / stopped / cut off
    const err = live ? '' : m.error || '';
    const cutOff = !!m.truncated && !err && !live;
    // A reply that thought until it ran out of room offers Retry at the level the PC suggests.
    const retryLevel = err && isLevel(m.retryEffort) && effortSupported() ? m.retryEffort : '';
    // A stopped screen run says why in its notice ("Screen control stopped: ..."): that line only.
    const screenStopped = err === 'Stopped' && notes.some((n) => n.startsWith(SCREEN_STOPPED));
    const noticeKey = `${err}|${opts.isLast && !opts.generating ? 1 : 0}|${cutOff ? 1 : 0}|${retryLevel}|${screenStopped ? 1 : 0}`;
    if (L.notice !== noticeKey) {
      L.notice = noticeKey;
      node.notice.removeAttribute('role');
      if (cutOff) {
        node.notice.hidden = false;
        node.notice.className = 'msg-cutoff';
        node.notice.textContent = CUT_OFF_NOTE;
      } else if (!err || screenStopped) {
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
          const retry = h('button', { type: 'button', class: `btn ${retryLevel ? 'btn-ghost' : 'btn-secondary'} btn-sm` }, icon('retry', 14), 'Retry');
          retry.addEventListener('click', () => regenerate());
          if (retryLevel) {
            const lower = h('button', { type: 'button', class: 'btn btn-secondary btn-sm msg-retry-effort' }, icon('thinking', 14), retryLabel(retryLevel));
            lower.addEventListener('click', () => regenerate({ effort: retryLevel }));
            kids.push(h('div', { class: 'msg-notice-actions' }, lower, retry));
          } else {
            kids.push(retry);
          }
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
      const newest = !!opts.isLast && !opts.generating && canRegenerate(state.chat);
      node.retryBtn.hidden = !newest || noticeHasRetry;
      // Small models often answer "I can't browse" with the tool in front of them: one click
      // writes the reply again with a web search as its first step.
      node.searchBtn.hidden = !(newest && !err && m.content && !nonCouncilSteps(stepsOf(m)).length && webState().on);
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

  // ---- artifacts: the cards in a reply and the panel beside the chat (ui/artifacts.js) ------
  const artPanel = mountArtifactPanel(document.getElementById('app'));
  const artSeen = new Set(); // replies whose artifact has opened the panel by itself once

  /** The artifacts in the text of this reply that is on screen (parsed once per text). */
  function artifactsOf(node) {
    const text = node.last.body || '';
    if (node.artSrc !== text) {
      node.artSrc = text;
      node.artFound = parseArtifacts(text);
    }
    return node.artFound;
  }

  /** What the panel needs to open the artifact at place `at` of this reply. */
  function artifactSpec(node, at) {
    const f = artifactsOf(node)[at];
    if (!f || !state.chat) return null;
    const ref = (node.msg.artifacts || []).find((r) => r && r.at === at) || null;
    return {
      title: f.title, language: f.language, kind: kindOf(f.language, f.content), content: f.content, writing: !f.closed,
      ref: ref ? { id: ref.id, version: ref.version } : null,
      source: { chatId: state.chat.id, messageId: node.msg.id, at },
    };
  }

  /** The place among the reply's artifacts of the card that was pressed. */
  function cardPlace(node, card) {
    const key = titleKey(card.dataset.artTitle);
    const same = [...node.body.querySelectorAll('.md-artifact')].filter((c) => titleKey(c.dataset.artTitle) === key);
    const places = artifactsOf(node).map((f, at) => (titleKey(f.title) === key ? at : -1)).filter((at) => at >= 0);
    const nth = Math.max(0, same.indexOf(card));
    return places.length ? places[Math.min(nth, places.length - 1)] : -1;
  }

  /**
   * After a reply's text was drawn: the open panel follows it, and on a wide window the first
   * artifact of a reply that is being written opens the panel by itself, once.
   */
  function syncArtifacts(node, m, live) {
    const found = artifactsOf(node);
    if (!found.length || !state.chat) return;
    const src = artPanel.source();
    if (src && src.chatId === state.chat.id && src.messageId === m.id) {
      const ref = (m.artifacts || []).find((r) => r && r.at === src.at) || null;
      artPanel.sync(src, found[src.at] || null, ref);
    }
    for (const card of node.body.querySelectorAll('.md-artifact')) {
      const at = cardPlace(node, card);
      card.classList.toggle('is-open', !!src && src.messageId === m.id && src.at === at && src.chatId === state.chat.id);
    }
    if (live && !artSeen.has(m.id) && window.innerWidth >= artPanel.WIDE && !isPhone()) {
      artSeen.add(m.id);
      const mine = artPanel.source();
      // Never take the panel away from something the person opened themselves in another reply
      // of this chat while it is still being read: only when it is closed or shows this chat's
      // previous version of the same thing.
      if (!artPanel.isOpen() || (mine && mine.chatId === state.chat.id)) {
        const spec = artifactSpec(node, found.length - 1);
        if (spec) {
          clearOpenCards();
          artPanel.open(spec, { focus: false });
        }
        syncArtifacts(node, m, live);
      }
    }
  }

  thread.addEventListener('click', (e) => {
    const card = e.target.closest('.art-card')?.closest('.md-artifact');
    if (!card) return;
    const node = nodes.get(card.closest('.msg-assistant')?.dataset.id);
    if (!node) return;
    const at = cardPlace(node, card);
    const src = artPanel.source();
    if (src && state.chat && src.chatId === state.chat.id && src.messageId === node.msg.id && src.at === at) {
      artPanel.close();
      return;
    }
    const spec = at >= 0 ? artifactSpec(node, at) : null;
    if (!spec) return;
    artSeen.add(node.msg.id);
    clearOpenCards();
    artPanel.open(spec);
    syncArtifacts(node, node.msg, !!node.msg.pending);
  });
  function clearOpenCards() {
    for (const card of thread.querySelectorAll('.md-artifact.is-open')) card.classList.remove('is-open');
  }
  document.addEventListener('oracle:artifact-closed', clearOpenCards);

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
        chat.queue = queueOf(ev);
        renderQueue();
        if (ev.message) {
          upsertMessage(ev.message);
          // Steps the PC already had are shown at once (a reload, a reconnect), each where it was.
          const g = new Map();
          for (const st of stepsOf(ev.message)) g.set(st.id, gateAt((ev.message.content || '').length, (ev.message.reasoning || '').length));
          gates.set(ev.message.id, g);
        }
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
      case 'queue':
        chat.queue = queueOf(ev);
        renderQueue();
        return false;
      case 'council': {
        // The council's whole record (Oracle 2.3): it changed shape (a turn began or ended).
        if (!ev.council || typeof ev.council !== 'object' || typeof ev.messageId !== 'string') return false;
        let m = findMsg(ev.messageId);
        if (!m) {
          upsertMessage({ id: ev.messageId, role: 'assistant', content: '', reasoning: '', pending: true });
          m = findMsg(ev.messageId);
        }
        m.council = ev.council;
        m.pending = true;
        scheduleRender();
        return false;
      }
      case 'councilText': {
        // More of the text a seat is writing.
        const m = typeof ev.messageId === 'string' ? findMsg(ev.messageId) : null;
        if (m && applyCouncilText(recordOf(m), ev)) scheduleRender();
        return false;
      }
      case 'step': {
        if (!ev.step || typeof ev.step !== 'object' || typeof ev.messageId !== 'string') return false;
        let m = findMsg(ev.messageId);
        if (!m) {
          upsertMessage({ id: ev.messageId, role: 'assistant', content: '', reasoning: '', pending: true });
          m = findMsg(ev.messageId);
        }
        // A new step waits behind the text and thinking that arrived before it (rule 1 of "Tools
        // and the typewriter"); a change to a step that is there already shows at once.
        let g = gates.get(m.id);
        if (!g) gates.set(m.id, (g = new Map()));
        if (typeof ev.step.id === 'string' && !g.has(ev.step.id)) g.set(ev.step.id, gateAt((m.content || '').length, (m.reasoning || '').length));
        m.steps = mergeStep(m.steps, ev.step);
        m.sources = mergeSources(m.sources, ev.sources);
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
        chat.queue = queueOf(ev);
        scheduleRender();
        notify('chat');
        refreshOwn();
        const note = ev.type === 'done' ? 'Reply finished.' : 'The reply stopped with an error.';
        whenShown(() => announce(note));
        // A waiting message went out as this reply finished: follow its reply.
        if (ev.type === 'done' && ev.next && typeof ev.next === 'object') whenShown(() => reloadChat(chatId));
        return true;
      }
      case 'idle':
        endTyping();
        instant = false;
        chat.queue = queueOf(ev);
        renderQueue();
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
    gates.clear();
    clear(thread);
    stick = true;
    if (artPanel.source() && artPanel.source().chatId !== id) artPanel.close({ restore: false });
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
    gates.clear();
    resetDraftTools();
    resetDraftEffort(); // (a new chat starts at Auto)
    resetDraftCouncil(); // (and with the council style of Settings → Council)
    clear(thread);
    if (artPanel.source()) artPanel.close({ restore: false });
    set({ chat: null, chatStatus: 'idle', chatError: '' });
    renderMode();
    renderTopbar();
    composer.focus();
  }

  function newChat() {
    navigate('#/new');
    requestAnimationFrame(() => composer.forceFocus());
  }

  /** A project's page is shown instead: let go of the open chat (its reply goes on on the PC). */
  function park() {
    if (!state.chat && state.chatStatus === 'idle') return;
    stopStream();
    endTyping();
    instant = false;
    nodes.clear();
    gates.clear();
    clear(thread);
    if (artPanel.source()) artPanel.close({ restore: false });
    set({ chat: null, chatStatus: 'idle', chatError: '' });
  }

  /**
   * The first message of a chat started on a project's page: the page made the chat (created, in
   * the project); it opens here and the message is sent as in any chat.
   */
  function adoptChat(created, payload) {
    stopStream();
    endTyping();
    instant = false;
    nodes.clear();
    gates.clear();
    clear(thread);
    stick = true;
    const chat = { ...created, messages: Array.isArray(created.messages) ? created.messages : [] };
    set({ chat, chatStatus: 'ready', chatError: '', route: { name: 'chat', id: chat.id } });
    renderMode();
    navigate(`#/chat/${encodeURIComponent(chat.id)}`);
    refreshChats();
    if (chat.generating) {
      // (The project chat is answering a thread's report: the message waits its turn.)
      connectStream(chat.id);
      renderThread();
      queueMessage(payload);
    } else {
      send(payload);
    }
    resetDraftEffort(); // (the level chosen on the project's page went with the first message)
    resetDraftCouncil(); // (and so did the council style)
  }

  async function send({ content, images, effort = chatLevel(), council = chatStyle() }) {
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
          // A switch changed in the menu before the chat existed goes with it; otherwise the PC
          // applies "On in new chats" (it does so only for an app that sends "tools").
          const tools = newChatTools();
          created = await api.post('/api/chats', { title: '', systemPrompt: '', ...(tools ? { tools } : {}) });
        } catch (err) {
          giveBack(err.message);
          return;
        }
        if (state.chat !== chat) { composer.restore(content, images); return; } // the owner moved on meanwhile
        Object.assign(chat, created, { messages: chat.messages, generating: true });
        delete chat._draft;
        resetDraftTools();
        resetDraftEffort();
        resetDraftCouncil();
        notify('chat');
        navigate(`#/chat/${chat.id}`);
      }
      let res;
      try {
        res = await api.post(`/api/chats/${encodeURIComponent(chat.id)}/send`, { content, images, ...effortBody(effort), ...councilBody(council) });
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
      adoptLevel(chat, effort); // (the PC keeps the level as the chat's own)
      if (councilBody(council).council) adoptStyle(chat, council); // (and the council style)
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

  // ---- the queue ---------------------------------------------------------------------------

  function renderQueue() {
    const chat = state.chat;
    queueRows.render(chat && chat.id ? queueOf(chat) : [], !!chat?.generating);
  }

  const queuePath = (chat, item = null) => `/api/chats/${encodeURIComponent(chat.id)}/queue${item ? `/${encodeURIComponent(item.id)}` : ''}`;

  /** A message sent while a reply is being written waits in the chat's queue on the PC. */
  async function queueMessage({ content, images, effort = chatLevel(), council = chatStyle() }) {
    const chat = state.chat;
    if (!chat || !chat.id) { composer.restore(content, images); return; }
    try {
      const res = await api.post(queuePath(chat), { content, images, ...effortBody(effort), ...councilBody(council) });
      if (state.chat !== chat) return;
      chat.queue = queueOf(res);
      renderQueue();
      if (res.sent) reloadChat(chat.id); // (the reply had just finished: it went out at once)
      else announce(QUEUE_T.queued);
    } catch (err) {
      if (state.chat === chat) composer.restore(content, images);
      toast(err.message, { kind: 'error' });
    }
  }

  /** "Send now": the PC stops the reply (keeping what was written) and sends this message. */
  async function sendQueuedNow(item) {
    const chat = state.chat;
    if (!chat || !chat.id) return;
    if (chat.generating) {
      instant = true; // what is still on its way of the stopped reply is shown at once
      endTyping();
      scheduleRender();
    }
    try {
      await api.post(`${queuePath(chat, item)}/send`, {});
    } catch (err) {
      instant = false;
      toast(err.message, { kind: 'error' });
      if (err.status === 404 && state.chat === chat) reloadChat(chat.id);
      return;
    }
    if (state.chat !== chat) return;
    instant = false;
    chat.queue = queueOf(chat).filter((q) => q.id !== item.id);
    renderQueue(); // (the row goes at once, and the keyboard with it to the message box)
    stick = true;
    reloadChat(chat.id);
  }

  async function editQueued(item, content) {
    const chat = state.chat;
    if (!chat || !chat.id) return false;
    try {
      const res = await api.patch(queuePath(chat, item), { content });
      if (state.chat === chat) { chat.queue = queueOf(res); renderQueue(); }
      return true;
    } catch (err) {
      toast(err.message, { kind: 'error' });
      if (err.status === 404 && state.chat === chat) reloadChat(chat.id);
      return err.status === 404;
    }
  }

  async function removeQueued(item) {
    const chat = state.chat;
    if (!chat || !chat.id) return;
    try {
      const res = await api.del(queuePath(chat, item));
      if (state.chat === chat) { chat.queue = queueOf(res); renderQueue(); }
    } catch (err) {
      toast(err.message, { kind: 'error' });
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

  /**
   * Write the last reply again. force: 'web_search' makes its first step a web search; effort: its
   * thinking level (else the chat's); council: its council style (else the chat's).
   */
  async function regenerate({ force = '', effort = '', council = '' } = {}) {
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
      const level = effort || chatLevel(chat);
      const style = council || chatStyle(chat);
      const res = await api.post(`/api/chats/${encodeURIComponent(chat.id)}/regenerate`, { ...(force ? { force } : {}), ...effortBody(level), ...councilBody(style) });
      if (state.chat !== chat) return;
      adoptLevel(chat, level);
      if (councilBody(style).council) adoptStyle(chat, style);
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
  on('chat route sidebarCollapsed connection auth projects', renderTopbar);
  // The line under the message box says when a new chat would send search words to the internet.
  let footKey = '';
  on('chat settings status draftTools', () => {
    const key = `${webState().on}`;
    if (key !== footKey && main.classList.contains('is-empty')) renderFoot();
    footKey = key;
  });
  on('connection', renderBanner);
  on('chat chatStatus', () => scheduleRender());
  on('chat chatStatus status', renderQueue);
  on('chats', noticeList);
  on('chats', () => { if (state.route.name === 'chat' && state.chat && chatKind(state.chat)) threadBar.render(state.chat); });
  // Oracle works in project chats and threads by itself: when the PC says something changed there
  // (Status.threads.version), the open one is read again, and a reply being written is followed.
  let threadsVersion = null;
  const followWork = () => {
    const chat = state.chat;
    if (!chat || !chat.id || state.route.name !== 'chat' || !chatKind(chat)) return;
    refreshChats(); // (the state and the checklist of the open thread come with the list)
    catchUp();
  };
  on('status', () => {
    const v = state.status?.threads?.version ?? null;
    if (v === threadsVersion) return;
    const first = threadsVersion === null;
    threadsVersion = v;
    if (!first) followWork();
  });
  onThreadChange((fresh) => {
    const chat = state.chat;
    if (fresh && chat && fresh.id === chat.id && !chat.generating && !sending) {
      Object.assign(chat, { thread: fresh.thread, kind: fresh.kind, updatedAt: chat.updatedAt });
      notify('chat');
    }
    followWork();
  });
  on('status', () => { if (state.chat?.generating) scheduleRender(); });
  on('settings', syncRain);
  on('settings', () => {
    if (main.classList.contains('is-empty')) {
      const text = greetingFor(state.settings?.userName);
      if (greetingFinal.textContent !== text) decodeGreeting();
    }
  });
  renderTopbar();
  renderBanner();
  syncRain();
  decodeGreeting();
  renderFoot();

  return {
    el: main,
    composer,
    openChat,
    openNew,
    newChat,
    park,
    adoptChat,
    stop,
    resume,
    get generating() { return !!state.chat?.generating; },
  };
}
