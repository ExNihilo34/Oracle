// What this browser may do, as plain functions (no DOM, so tests/web can import them).
//
// The PC itself (auth.local) may do everything. A paired device (an iPhone, another computer) may
// not do what decides what runs on the PC or who can reach it: make pairing codes, rename or
// remove other devices, change remote access, install or update llama.cpp, add model folders, or
// change the settings in PC_ONLY_SETTINGS. The gateway refuses those with 403
// (oracle/gateway/server.py); the web app hides them instead of letting them fail.

/** Settings only the PC itself may change (server.py PC_ONLY_SETTINGS). */
export const PC_ONLY_SETTINGS = Object.freeze(['enginePath', 'engineBackend', 'remoteMode', 'requireLoginOnPC', 'startAtLogin']);

/** The one line shown where a PC-only control would be. */
export const PC_ONLY_NOTE = 'You can change this on the PC running Oracle.';

/**
 * True when this browser is the PC running Oracle. Anything else (including an answer without
 * "local", which no current server sends) counts as another device, so PC-only controls stay hidden.
 */
export function onPC(auth) {
  return !!auth && auth.local === true;
}

/** May this browser rename or remove that device? On the PC: any device. Elsewhere: only itself. */
export function canManageDevice(auth, device) {
  return onPC(auth) || !!(device && device.current === true);
}

const LOOPBACK = /^(localhost|127(\.\d+){3}|\[?::1\]?)$/i;

/** False for addresses only the PC itself can open (127.0.0.1, localhost) and for anything that isn't http(s). */
export function reachableFromOtherDevices(url) {
  try {
    const u = new URL(url);
    return (u.protocol === 'http:' || u.protocol === 'https:') && !LOOPBACK.test(u.hostname);
  } catch {
    return false;
  }
}

function v1(base) {
  try {
    const u = new URL(base);
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return '';
    return `${u.origin}${u.pathname.replace(/\/+$/, '')}/v1`;
  } catch {
    return '';
  }
}

/**
 * The OpenAI-compatible base URLs to show with a new API key: this PC's own address (the page's
 * origin, e.g. http://127.0.0.1:8484) and, when remote access is on, the address other devices use
 * (Tailscale or home network). Returns [{label, url}], the PC first.
 */
export function apiBaseUrls(origin, remote) {
  const out = [];
  const here = v1(origin);
  if (here) out.push({ id: 'pc', label: 'On this PC', url: here });
  if (remote && remote.state === 'on' && remote.url && reachableFromOtherDevices(remote.url)) {
    const there = v1(remote.url);
    if (there && there !== here) {
      out.push({ id: 'remote', label: remote.mode === 'lan' ? 'From your home network' : 'From your other devices', url: there });
    }
  }
  return out;
}

/**
 * Should first-run setup close by itself? Yes once the server says setup is done (firstRun is
 * false) and this page didn't get there itself: setup was finished from the tray or another tab,
 * or a model became ready. When this page started the install or download, its own steps carry
 * on (pick the model, "You're all set") instead.
 */
export function setupDoneElsewhere(status, { ownAction = false } = {}) {
  return !!status && status.firstRun === false && !ownAction;
}
