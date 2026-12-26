// Oracle web app entry: boot (auth → pairing / first-run setup / app), hash routing, the sidebar
// and phone drawer, keyboard shortcuts, the on-screen-keyboard aware viewport, and the service
// worker. Components live in ./ui/*.js; this file only wires them together.
import { api, connectEvents, onUnauthorized } from './api.js';
import { h, mark, isPhone, coarsePointer, storage } from './ui/dom.js';
import { state, set, on, navigate } from './ui/store.js';
import { initTooltips, closePopover, popoverOpen, dialogOpen, dialogCount } from './ui/overlay.js';
import { createSidebar } from './ui/sidebar.js';
import { createMain } from './ui/chat.js';
import { refreshChats, chatTitle } from './ui/chatops.js';
import { createProjectsView } from './ui/projects.js';
import { loadProjects, projectsSupported, projectName } from './ui/projectops.js';
import { refreshModels, initModelWatch, openModelPicker } from './ui/modelpicker.js';
import { openSettings, closeSettings, settingsOpen, settingsMayClose, settingsGuardedPage, loadSettings } from './ui/settings.js';
import { initDownloadWatch } from './ui/downloads.js';
import { mountPairing } from './ui/pairing.js';
import { mountOnboarding } from './ui/onboarding.js';
import { initScreenUI } from './ui/screenbar.js';
import { initFolderUI } from './ui/workfolders.js';
import { initReachUI } from './ui/reach.js';
import { initApprovals, openPermissions, hasApprovals } from './ui/approvals.js';
import { initReminders } from './ui/reminders.js';
import { initAsking } from './ui/asking.js';
import { initTemporary, askTemporary } from './ui/temporary.js';
import { waitingChats } from './ui/ownstate.js';
import { monitorSupported } from './ui/monitorstate.js';
import { coverShown, rememberAppWindow, isAppWindow } from './ui/screenstate.js';
import { mountArtifactPanel } from './ui/artifacts.js';
import { initUpdateNotices, reloadSafe, updateInstalling } from './ui/updates.js';
import { toast } from './ui/toasts.js';
import { openPalette, paletteOpen } from './ui/palette.js';
import { openShortcuts, shortcutsOpen } from './ui/shortcuts.js';
import { applyAppearance, initCodeBlocks } from './ui/appearance.js';

const appEl = document.getElementById('app');
const skeleton = [...appEl.childNodes].map((n) => n.cloneNode(true));

let phase = 'boot'; // boot | pairing | loading | onboarding | app | error
let events = null;
let screen = null; // the mounted full-screen view (pairing / onboarding), {destroy()}
let shell = null; // {sidebar, main, projects, scrim, view}: view is main or projects, whichever is shown
let pairedViaLink = false;
let lastBaseHash = '#/new';
let settingsPushed = false;
let closingSettings = false;
let routedOnce = false;
let retryTimer = 0;

// ---------------------------------------------------------------------------------------------
// Routing
// ---------------------------------------------------------------------------------------------

function parseRoute(hash = location.hash) {
  let raw = hash.replace(/^#/, '');
  try { raw = decodeURIComponent(raw); } catch { /* keep raw */ }
  const pair = /^\/?pair=([A-Za-z0-9 -]{1,20})/i.exec(raw);
  if (pair) return { name: 'new', pair: pair[1] };
  const parts = raw.replace(/^\/+/, '').split('/').filter(Boolean);
  if (parts[0] === 'chat' && parts[1]) return { name: 'chat', id: parts[1] };
  if (parts[0] === 'projects' && !parts[1]) return { name: 'projects' };
  if (parts[0] === 'project' && parts[1]) return { name: 'project', id: parts[1] };
  if (parts[0] === 'settings') return { name: 'settings', tab: parts[1] || '', sub: parts.slice(2).join('/') };
  return { name: 'new' };
}

const settingsHash = (tab, sub) => `#/settings${tab ? `/${tab}` : ''}${tab && sub ? `/${sub}` : ''}`;

/**
 * The browser's Back (a swipe on the iPhone, the mouse's Back button) is leaving a settings page
 * with changes that may not be saved. Done, the X, Esc and the tabs ask before they leave; this
 * way out is only known once the address has changed. So the page's address is put back (from the
 * entry Back landed on, that restores the history as it was), the page asks, and if the answer is
 * to leave, Settings goes where Back was going.
 */
async function holdSettingsRoute(page, wanted) {
  history.pushState(history.state, '', settingsHash(page.tab, page.sub));
  if (!(await settingsMayClose()) || !settingsOpen()) return;
  if (parseRoute().name !== 'settings') return; // (the address moved on meanwhile; that route applies)
  if (settingsPushed && wanted === lastBaseHash) closeSettings(); // goes back, as Done does
  else navigate(wanted, { replace: true });
}

function applyRoute() {
  if (!shell) return;
  const r = parseRoute();
  const guarded = settingsGuardedPage();
  if (guarded && !(r.name === 'settings' && r.tab === guarded.tab && r.sub === guarded.sub)) {
    holdSettingsRoute(guarded, location.hash || '#/new');
    return;
  }
  if (r.name === 'settings' && closingSettings) {
    // "Back" from settings landed on another settings entry: leave settings for good.
    navigate(lastBaseHash, { replace: true });
    return;
  }
  closingSettings = false;
  if (r.name === 'settings') {
    if (!settingsOpen()) {
      // Opened from inside the app (a pushed history entry) → closing goes back to it.
      settingsPushed = routedOnce;
      if (!routedOnce) applyBase(parseRoute(lastBaseHash));
    }
    routedOnce = true;
    closeDrawer();
    openSettings(r.tab, r.sub, {
      navigateTo: (tab, sub) => navigate(settingsHash(tab, sub), { replace: true }),
      onClose: onSettingsClosed,
    });
    return;
  }
  routedOnce = true;
  lastBaseHash = location.hash || '#/new';
  if (settingsOpen()) closeSettings();
  applyBase(r);
}

/** Show the chat column or the projects pages (only one is in the page at a time). */
function showView(view) {
  if (shell.view === view) return;
  shell.view = view;
  appEl.replaceChildren(shell.sidebar.el, shell.scrim, view.el, shell.artifacts.el);
  syncSidebar();
}

function applyBase(r) {
  closeDrawer();
  closePopover();
  if ((r.name === 'projects' || r.name === 'project') && !projectsSupported()) {
    // An older Oracle on the PC has no projects (or the address is from somewhere else): a new chat.
    navigate('#/new', { replace: true });
    return;
  }
  if (r.name === 'projects' || r.name === 'project') {
    shell.main.park();
    if (state.route.name !== r.name || state.route.id !== r.id) set({ route: r.id ? { name: r.name, id: r.id } : { name: r.name } });
    showView(shell.projects);
    if (r.name === 'projects') shell.projects.showList();
    else shell.projects.showProject(r.id);
    return;
  }
  shell.projects.leave();
  showView(shell.main);
  if (r.name === 'chat') {
    if (state.route.name !== 'chat' || state.route.id !== r.id) set({ route: { name: 'chat', id: r.id } });
    shell.main.openChat(r.id);
  } else {
    if (state.route.name !== 'new') set({ route: { name: 'new' } });
    shell.main.openNew();
  }
}

function onSettingsClosed() {
  if (parseRoute().name !== 'settings') return; // closed because the route moved on
  if (settingsPushed) {
    closingSettings = true;
    history.back();
  } else {
    navigate(lastBaseHash, { replace: true });
  }
}

// ---------------------------------------------------------------------------------------------
// Sidebar (desktop) and drawer (phone)
// ---------------------------------------------------------------------------------------------

function toggleSidebar() {
  if (isPhone()) {
    set({ drawerOpen: !state.drawerOpen });
    return;
  }
  const collapsed = !state.sidebarCollapsed;
  storage('sidebarCollapsed', collapsed ? '1' : '0');
  set({ sidebarCollapsed: collapsed });
}

function openDrawer() {
  if (isPhone()) set({ drawerOpen: true });
}

function closeDrawer() {
  if (state.drawerOpen) set({ drawerOpen: false });
}

function syncSidebar() {
  if (!shell) return;
  const phone = isPhone();
  const hidden = phone ? !state.drawerOpen : state.sidebarCollapsed;
  const { sidebar } = shell;
  const main = shell.view || shell.main;
  const hadFocus = sidebar.el.contains(document.activeElement);
  appEl.classList.toggle('sidebar-collapsed', !phone && state.sidebarCollapsed);
  appEl.classList.toggle('drawer-open', phone && state.drawerOpen);
  sidebar.setCollapsedLabel(state.sidebarCollapsed);
  sidebar.el.inert = hidden;
  sidebar.el.toggleAttribute('aria-hidden', hidden);
  main.el.inert = phone && state.drawerOpen;
  if (hidden && hadFocus) {
    const target = main.el.querySelector(phone ? '.topbar-left .only-phone' : '.topbar-left .only-desktop');
    target?.focus({ preventScroll: true });
  }
}

function initDrawerGestures(sidebarEl, scrim) {
  let g = null;
  document.addEventListener('touchstart', (e) => {
    g = null;
    if (!shell || phase !== 'app' || !isPhone() || e.touches.length !== 1 || dialogOpen() || popoverOpen()) return;
    const t = e.touches[0];
    const open = state.drawerOpen;
    if (!open && t.clientX > 20) return;
    g = { x: t.clientX, y: t.clientY, t: performance.now(), open, dragging: false, dx: 0, p: open ? 1 : 0 };
  }, { passive: true });
  document.addEventListener('touchmove', (e) => {
    if (!g) return;
    const t = e.touches[0];
    const dx = t.clientX - g.x;
    const dy = t.clientY - g.y;
    if (!g.dragging) {
      if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
      if (Math.abs(dy) > Math.abs(dx) || (g.open ? dx > 0 : dx < 0)) { g = null; return; }
      g.dragging = true;
      appEl.classList.add('is-dragging');
    }
    const w = sidebarEl.getBoundingClientRect().width || 300;
    const offset = Math.max(-w, Math.min(0, g.open ? dx : dx - w));
    g.p = 1 + offset / w;
    g.dx = dx;
    sidebarEl.style.transform = `translateX(${offset}px)`;
    scrim.style.opacity = String(g.p);
    scrim.style.pointerEvents = 'auto';
  }, { passive: true });
  const end = () => {
    if (!g) return;
    const s = g;
    g = null;
    if (!s.dragging) return;
    const v = s.dx / Math.max(1, performance.now() - s.t); // px per ms
    const open = s.open ? !(s.p < 0.6 || v < -0.4) : (s.p > 0.4 || v > 0.4);
    appEl.classList.remove('is-dragging');
    sidebarEl.style.transform = '';
    scrim.style.opacity = '';
    scrim.style.pointerEvents = '';
    if (open !== state.drawerOpen) set({ drawerOpen: open });
  };
  document.addEventListener('touchend', end, { passive: true });
  document.addEventListener('touchcancel', end, { passive: true });
}

// ---------------------------------------------------------------------------------------------
// Viewport: keep the app (and the composer) above the on-screen keyboard
// ---------------------------------------------------------------------------------------------

function syncViewport() {
  const vv = window.visualViewport;
  const root = document.documentElement.style;
  if (!vv || vv.scale > 1.01) {
    root.removeProperty('--app-h');
    root.removeProperty('--app-y');
    appEl.classList.remove('kb-open');
    return;
  }
  const full = document.documentElement.clientHeight || window.innerHeight;
  const height = Math.round(vv.height);
  // Keep the conversation pinned to its latest message when the keyboard opens or closes.
  const scroller = shell && shell.view === shell.main ? shell.main.el.querySelector('.scroller') : null;
  const pinned = scroller && scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 48;
  root.setProperty('--app-h', `${height}px`);
  root.setProperty('--app-y', `${Math.max(0, Math.round(vv.offsetTop))}px`);
  if (pinned) scroller.scrollTop = scroller.scrollHeight;
  const kb = full - height > 120;
  if (kb !== appEl.classList.contains('kb-open')) {
    appEl.classList.toggle('kb-open', kb);
    document.dispatchEvent(new CustomEvent('oracle:keyboard', { detail: { open: kb } }));
  }
}

let lastPhone = isPhone();
let resizeTimer = 0;
function onResize() {
  syncViewport();
  const phone = isPhone();
  if (phone !== lastPhone) {
    lastPhone = phone;
    appEl.classList.add('is-resizing');
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => appEl.classList.remove('is-resizing'), 120);
    if (!phone) closeDrawer();
    syncSidebar();
  }
}

// ---------------------------------------------------------------------------------------------
// Keyboard shortcuts
// ---------------------------------------------------------------------------------------------

/** Ctrl+Shift+O: a new chat from anywhere in the app, also from inside Settings. */
async function startNewChat() {
  closePopover();
  if (!settingsOpen()) {
    shell.main.newChat();
    return;
  }
  if (!(await settingsMayClose()) || !settingsOpen()) return;
  // Settings is its own history entry and closing it goes "back", which would land on the chat that
  // was open before and undo the new chat. Put the new chat in its place instead.
  navigate('#/new', { replace: true });
  requestAnimationFrame(() => shell?.main.composer.forceFocus());
}

function isTyping(el) {
  if (!el) return false;
  return el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName);
}

/** Open the chat before (-1) or after (1) the open one in the sidebar's list. False when there is none. */
function stepChat(dir) {
  const ids = [...new Set([...document.querySelectorAll('.sidebar .chat-list .chat-row[data-id]')].map((r) => r.dataset.id))];
  if (!ids.length) return false;
  const r = parseRoute();
  const at = r.name === 'chat' ? ids.indexOf(r.id) : -1;
  const next = at < 0 ? (dir > 0 ? ids[0] : null) : ids[at + dir];
  if (!next) return false;
  navigate(`#/chat/${next}`);
  return true;
}

/** What the quick jump and the shortcuts can do besides opening pages. */
const frame = {
  newChat: () => startNewChat(),
  toggleSidebar: () => toggleSidebar(),
  shortcuts: () => openShortcuts(),
  toggleMonitor: () => {
    if (state.sidebarCollapsed) toggleSidebar();
    shell?.sidebar.toggleMonitor();
  },
  temporaryChat: () => { askTemporary(); startNewChat(); },
  /** The message box on the page now, or null (Settings, the list of projects). */
  box: () => (!shell || settingsOpen() ? null : shell.view === shell.main ? shell.main.composer : shell.projects.mode === 'project' ? shell.projects.composer : null),
  /** The question of the open chat, else the chat that waits longest. False when nothing waits. */
  question: () => {
    if (!shell) return false;
    if (!settingsOpen() && shell.view === shell.main && shell.main.goToQuestion()) return true;
    const waits = waitingChats(state.chats, { open: '', screen: '' });
    if (!waits.length) return false;
    const here = waits.find((c) => state.route.name === 'chat' && c.id === state.route.id && !settingsOpen());
    const next = here || waits[waits.length - 1]; // (the list has the newest first)
    shell.main.goToQuestion(true);
    if (!here) navigate(`#/chat/${encodeURIComponent(next.id)}`);
    return true;
  },
};

function onKeyDown(e) {
  if (!shell || phase !== 'app' || e.defaultPrevented || e.isComposing) return;
  const mod = e.ctrlKey || e.metaKey;
  const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if (mod && !e.altKey) {
    if (key === 'b' && !e.shiftKey && !dialogOpen()) {
      e.preventDefault();
      toggleSidebar();
    } else if (key === 'o' && e.shiftKey) {
      e.preventDefault();
      startNewChat();
    } else if (key === ',' && !e.shiftKey) {
      e.preventDefault();
      if (!settingsOpen()) navigate('#/settings/general');
    } else if (key === 'k' && !e.shiftKey && (!dialogOpen() || paletteOpen())) {
      // Quick jump (Oracle 3.0, ui/palette.js): chats, projects, actions, models and settings.
      e.preventDefault();
      openPalette(frame);
    } else if (key === '/' && (!dialogOpen() || shortcutsOpen())) {
      e.preventDefault();
      openShortcuts();
    } else if (key === 'j' && !e.shiftKey && !dialogOpen() && !isPhone() && monitorSupported(state.status)) {
      e.preventDefault();
      frame.toggleMonitor();
    } else if (key === 'y' && e.shiftKey && !dialogOpen()) {
      e.preventDefault();
      if (!frame.question()) toast('Nothing is waiting for your answer.');
    } else if (key === 'a' && e.shiftKey && !dialogOpen() && hasApprovals()) {
      e.preventDefault();
      openPermissions();
    } else if ((key === 'd' || key === 'l') && e.shiftKey && !dialogOpen() && frame.box()) {
      // Voice: D types what is said, L talks with Oracle.
      e.preventDefault();
      if (!e.repeat) frame.box().press(key === 'd' ? 'mic' : 'talk');
    }
    return;
  }
  // Alt+↑ / Alt+↓ (⌥ on a Mac): the chat above or below the open one in the sidebar's list.
  if (e.altKey && !e.shiftKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown') && !dialogOpen() && !popoverOpen()) {
    const el = document.activeElement;
    if (isTyping(el) && (el.isContentEditable || el.value)) return; // (moving through the words typed)
    if (stepChat(e.key === 'ArrowDown' ? 1 : -1)) e.preventDefault();
    return;
  }
  if (e.key === 'Escape') {
    if (dialogOpen() || popoverOpen()) return;
    if (state.drawerOpen) { e.preventDefault(); closeDrawer(); return; }
    if (shell.view === shell.main && shell.main.generating) { e.preventDefault(); shell.main.stop(); }
    return;
  }
  // Start typing anywhere to write in the composer (desktop): the chat's, or a project page's.
  const composer = shell.view === shell.main ? shell.main.composer : shell.projects.mode === 'project' ? shell.projects.composer : null;
  if (composer && !e.altKey && e.key.length === 1 && e.key !== ' ' && !isTyping(document.activeElement) &&
      !dialogOpen() && !popoverOpen() && !coarsePointer()) {
    composer.forceFocus();
  }
}

// ---------------------------------------------------------------------------------------------
// Screens: boot error, pairing, first run, app
// ---------------------------------------------------------------------------------------------

function resetToSkeleton() {
  appEl.className = 'app is-booting';
  appEl.setAttribute('aria-busy', 'true');
  appEl.replaceChildren(...skeleton.map((n) => n.cloneNode(true)));
  prepareSkeleton();
}

function prepareSkeleton() {
  appEl.classList.toggle('skel-chat', parseRoute().name === 'chat');
}

function settle() {
  appEl.className = 'app';
  appEl.removeAttribute('aria-busy');
}

function stopEvents() {
  events?.stop();
  events = null;
}

function startEvents() {
  stopEvents();
  let lost = false;
  events = connectEvents({
    // The PC's own app window says so: after an update the new Oracle then doesn't open another.
    path: isAppWindow() ? '/api/events?w=app' : '/api/events',
    quick: () => updateInstalling(state.status),
    onStatus: (status) => set({ status }),
    onConnection: (connection) => {
      set({ connection });
      if (connection !== 'ok') lost = true;
      else if (lost) {
        // Back after a break. Oracle may have restarted meanwhile, and things may have changed on
        // another device: load again what this page only keeps a copy of.
        lost = false;
        catchUp({ settings: true });
      }
    },
  });
}

let caughtUp = 0;
/**
 * Bring the page up to date with the PC: the chat list, the open conversation and (after a break
 * or a long time away) the settings. Called when the app comes back to the front, when the
 * connection returns, and every 15 s while the page is visible, so what another device did shows
 * up here without a reload.
 */
function catchUp({ settings = false } = {}) {
  if (phase !== 'app' && phase !== 'onboarding') return;
  if (settings) loadSettings().catch(() => { /* keep what we have */ });
  if (phase !== 'app') return;
  caughtUp = Date.now();
  if (shell?.view === shell?.projects) shell.projects.resume();
  else shell?.main.resume();
  refreshChats();
  loadProjects();
}

function showBootError(err) {
  phase = 'error';
  stopEvents();
  screen?.destroy?.();
  screen = null;
  settle();
  const offline = !err || !err.status;
  const retry = h('button', { type: 'button', class: 'btn btn-primary' }, 'Try again');
  const note = h('p', { class: 'boot-note' }, offline ? 'Trying again automatically…' : '');
  const view = h('div', { class: 'screen', role: 'main' },
    h('div', { class: 'screen-inner boot-error' },
      mark(40),
      h('h1', {}, offline ? 'Can’t reach Oracle' : 'Oracle couldn’t start'),
      h('p', {}, offline ? 'Make sure the computer that runs Oracle (your PC or Mac) is on and not asleep, Oracle is running on it, and this device is online.' : err.message),
      retry,
      offline ? note : null));
  appEl.replaceChildren(view);
  const again = () => {
    clearTimeout(retryTimer);
    resetToSkeleton();
    boot();
  };
  retry.addEventListener('click', again);
  if (offline) {
    const probe = async () => {
      if (phase !== 'error') return;
      try {
        await api.get('/api/ping');
        again();
      } catch {
        retryTimer = setTimeout(probe, 5000);
      }
    };
    retryTimer = setTimeout(probe, 5000);
  }
}

function showPairing() {
  phase = 'pairing';
  stopEvents();
  closePopover();
  if (settingsOpen()) closeSettings();
  screen?.destroy?.();
  const code = parseRoute().pair || '';
  settle();
  screen = mountPairing(appEl, {
    code,
    autoSubmit: !!code,
    rain: storage('digitalRain') !== '0',
    rainStrength: storage('rainStrength') === 'full' ? 'full' : 'quiet',
    local: !!state.auth?.local,
    onPaired: () => {
      screen?.destroy?.();
      screen = null;
      if (shell) {
        location.reload(); // the old views are still subscribed to the store; start clean
        return;
      }
      if (code) pairedViaLink = true;
      resetToSkeleton();
      boot();
    },
  });
}

async function boot() {
  phase = 'boot';
  prepareSkeleton();
  let auth;
  try {
    auth = await api.get('/api/auth');
  } catch (err) {
    showBootError(err);
    return;
  }
  set({ auth });
  if (!auth || !auth.authenticated) {
    showPairing();
    return;
  }
  await startApp();
}

async function startApp() {
  phase = 'loading';
  startEvents();
  try {
    await Promise.all([
      api.get('/api/settings').then((settings) => {
        set({ settings });
        storage('digitalRain', settings && settings.digitalRain === false ? '0' : '1');
        storage('rainStrength', settings && settings.rainStrength === 'full' ? 'full' : 'quiet');
      }),
      api.get('/api/status').then((status) => { if (!state.status) set({ status }); }),
    ]);
  } catch (err) {
    if (phase !== 'loading') return; // a 401 already switched to pairing
    showBootError(err);
    return;
  }
  // Chats and models: wait briefly so the first frame is complete, but never block on them.
  await Promise.race([Promise.allSettled([refreshChats(), refreshModels(), loadProjects()]), new Promise((r) => setTimeout(r, 1500))]);
  if (phase !== 'loading') return;
  if (state.status && state.status.firstRun) {
    phase = 'onboarding';
    settle();
    screen = mountOnboarding(appEl, {
      // Also called when setup was finished somewhere else (the tray, another tab): load fresh data.
      onDone: () => {
        if (phase !== 'onboarding') return;
        screen?.destroy?.();
        screen = null;
        refreshModels();
        refreshChats();
        loadProjects();
        api.get('/api/settings').then((settings) => set({ settings })).catch(() => { /* keep what we have */ });
        buildShell();
      },
    });
    return;
  }
  buildShell();
}

function buildShell() {
  phase = 'app';
  if (!shell) {
    const sidebar = createSidebar({ openModelPicker, toggleSidebar, closeDrawer });
    const main = createMain({
      openModelPicker,
      toggleSidebar,
      openDrawer,
      pairTip: () => pairedViaLink || !!parseRoute().pair,
    });
    const projects = createProjectsView({
      openModelPicker,
      toggleSidebar,
      openDrawer,
      newChat: () => main.newChat(),
      // A chat started on a project's page opens in the chat column and gets its first message.
      startChat: (created, payload) => {
        showView(main);
        shell.projects.leave();
        main.adoptChat(created, payload);
      },
      // A voice conversation started there: in the project chat (created), which opens as above,
      // or on the new-chat screen for a new chat in the project (made when the person speaks).
      readyTalk: () => main.readyTalk(),
      talkChat: (created, projectId) => {
        showView(main);
        shell.projects.leave();
        if (created) {
          main.talkIn(created);
          return;
        }
        // (The address changes without a route of its own: that would end the conversation.)
        history.pushState(history.state, '', '#/new');
        lastBaseHash = '#/new';
        set({ route: { name: 'new' } });
        main.talkNew(projectId);
      },
    });
    const scrim = h('div', { class: 'drawer-scrim', 'aria-hidden': 'true' });
    scrim.addEventListener('click', closeDrawer);
    shell = { sidebar, main, projects, scrim, artifacts: mountArtifactPanel(appEl), view: null };
    initModelWatch();
    initDownloadWatch();
    initScreenUI({ openModelPicker });
    initFolderUI();
    initReachUI();
    initApprovals();
    initReminders();
    initAsking();
    initTemporary();
    initUpdateNotices({
      on, state, toast, navigate, storage,
      // Oracle was updated while this page was open: load the new page at once, unless that would
      // throw away a dialog or words being typed (Settings → About, where Install is, is fine).
      canReloadNow: () => reloadSafe({
        dialogs: dialogCount(), settings: settingsOpen(), settingsGuarded: !!settingsGuardedPage(),
        typing: [...document.querySelectorAll('textarea')].some((t) => t.value.trim()),
      }),
    });
    initDrawerGestures(sidebar.el, scrim);
    on('sidebarCollapsed drawerOpen', syncSidebar);
    on('drawerOpen', () => {
      if (state.drawerOpen) {
        requestAnimationFrame(() => sidebar.el.querySelector('.nav-row')?.focus({ preventScroll: true }));
      }
    });
    on('chat chats route project projects status', updateTitle);
    // Status says whether the PC has projects at all; the first time it does, load them.
    on('status', () => { if (projectsSupported() && !state.projectsLoaded) loadProjects(); });
    // Threads work by themselves: when the PC says one changed, the lists that show them ask again
    // (at most twice a second, however fast a thread works).
    let threadsSeen = null;
    let threadsTimer = 0;
    on('status', () => {
      const v = state.status?.threads?.version ?? null;
      if (v === threadsSeen) return;
      const first = threadsSeen === null;
      threadsSeen = v;
      if (first || threadsTimer) return;
      threadsTimer = setTimeout(() => {
        threadsTimer = 0;
        refreshChats();
        loadProjects();
      }, 500);
    });
    // Oracle 3.0: any device changed the list of chats or projects (a new chat, a message, a reply
    // that started or ended, a rename): ask again at once instead of at the next quarter minute.
    let chatsSeen = null;
    let chatsTimer = 0;
    on('status', () => {
      const v = state.status?.chats?.version ?? null;
      if (v === chatsSeen) return;
      const first = chatsSeen === null;
      chatsSeen = v;
      if (first || chatsTimer) return;
      chatsTimer = setTimeout(() => {
        chatsTimer = 0;
        caughtUp = Date.now();
        refreshChats();
        loadProjects();
      }, 250);
    });
    // Oracle 3.0: this machine shows the chats of another one (Settings → Machines), or its own
    // again because that one can't be reached. The lists come from somewhere else then.
    let syncSeen = null;
    on('status', () => {
      const sync = state.status?.sync;
      const now = sync ? `${sync.state}|${sync.home || ''}` : '';
      if (now === syncSeen) return;
      const first = syncSeen === null;
      const was = syncSeen;
      syncSeen = now;
      if (first) return;
      refreshChats().then(() => {
        const r = parseRoute();
        if (r.name === 'chat' && !state.chats.some((c) => c.id === r.id)) navigate('#/new');
      });
      loadProjects();
      if (sync?.state === 'linked') toast(sync.text || 'Showing the chats of your other machine.', { kind: 'success', key: 'sync' });
      else if (['offline', 'loop', 'missing', 'refused'].includes(sync?.state) && was?.startsWith('linked')) {
        toast(sync.text, { kind: 'warning', duration: 10000, key: 'sync' });
      }
    });
    window.addEventListener('hashchange', applyRoute);
    document.addEventListener('keydown', onKeyDown);
  }
  settle();
  shell.view = null;
  showView(shell.main);
  applyRoute();
  syncViewport();
}

function updateTitle() {
  const chat = state.chat;
  const r = state.route;
  let title = chat && r.name === 'chat' ? chatTitle(chat) : '';
  if (r.name === 'projects') title = 'Projects';
  else if (r.name === 'project') {
    const p = state.project?.id === r.id ? state.project : state.projects.find((x) => x.id === r.id);
    title = p ? projectName(p) : 'Projects';
  }
  // (Which chat, or what it asks about, is not said: the title shows in the taskbar.)
  if (state.chats.some((c) => c.asking === true)) title = 'Your answer is needed';
  if (coverShown()) title = ''; // while Oracle controls the PC, nothing of the chat shows (design 1.5)
  document.title = title ? `${title} – Oracle` : 'Oracle';
}

// ---------------------------------------------------------------------------------------------
// Start
// ---------------------------------------------------------------------------------------------

applyAppearance(); // text size, chat width and long code lines of this device (Settings → Appearance)
initCodeBlocks(); // the Wrap button of every code block
set({ sidebarCollapsed: storage('sidebarCollapsed') === '1' });
rememberAppWindow(); // the PC opens its app window with ?w=app (screen control works only there)
initTooltips();

onUnauthorized(() => {
  if (phase === 'loading' || phase === 'onboarding' || phase === 'app') showPairing();
});

document.addEventListener('oracle:focus-composer', () => {
  requestAnimationFrame(() => (shell?.view === shell?.projects ? shell.projects.composer : shell?.main.composer)?.focus());
});

let lastWake = 0;
const wake = () => {
  if (phase !== 'app' && phase !== 'onboarding') return;
  // Several of these events arrive together (focus + visibilitychange): once is enough.
  const now = Date.now();
  if (now - lastWake < 2000) return;
  lastWake = now;
  events?.retryNow();
  catchUp({ settings: true });
};
document.addEventListener('visibilitychange', () => { if (!document.hidden) wake(); });
// A desktop window that was only behind another one stays "visible": coming back to it is a focus.
window.addEventListener('focus', wake);
window.addEventListener('online', wake);
window.addEventListener('pageshow', (e) => { if (e.persisted) wake(); });
// Nothing tells the page that another device wrote in a chat or added one, so ask now and then.
setInterval(() => {
  if (phase !== 'app' || document.hidden || state.connection !== 'ok') return;
  // The list says which chats changed; the open one loads its new messages when it is among them.
  if (Date.now() - caughtUp >= 14000) { caughtUp = Date.now(); refreshChats(); loadProjects(); }
}, 15000);

window.addEventListener('resize', onResize);
window.visualViewport?.addEventListener('resize', syncViewport);
window.visualViewport?.addEventListener('scroll', syncViewport);
syncViewport();

if ('serviceWorker' in navigator && window.isSecureContext) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => { /* the app works without it */ });
  });
}

boot();
