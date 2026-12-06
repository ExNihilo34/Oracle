// Oracle service worker: keeps a copy of the app shell so the app opens instantly and still shows
// its "Reconnecting…" state when the PC can't be reached. Never caches /api or /v1.
const CACHE = 'oracle-shell-v9';
// Every file under /assets must be listed (tests/web/sw.test.mjs checks): a module missing here
// isn't there offline, and then the app can't start at all.
const SHELL = [
  '/',
  '/assets/app.css',
  '/assets/app.js',
  '/assets/api.js',
  '/assets/markdown.js',
  '/assets/rain.js',
  '/assets/icons.js',
  '/assets/ui/dom.js',
  '/assets/ui/store.js',
  '/assets/ui/overlay.js',
  '/assets/ui/toasts.js',
  '/assets/ui/sidebar.js',
  '/assets/ui/chat.js',
  '/assets/ui/typewriter.js',
  '/assets/ui/steps.js',
  '/assets/ui/toolsmenu.js',
  '/assets/ui/screenstate.js',
  '/assets/ui/screenbar.js',
  '/assets/ui/effort.js',
  '/assets/ui/queue.js',
  '/assets/ui/queuestate.js',
  '/assets/ui/effortpicker.js',
  '/assets/ui/chatops.js',
  '/assets/ui/composer.js',
  '/assets/ui/modelpicker.js',
  '/assets/ui/settings.js',
  '/assets/ui/pairing.js',
  '/assets/ui/paircode.js',
  '/assets/ui/onboarding.js',
  '/assets/ui/access.js',
  '/assets/ui/apikey.js',
  '/assets/ui/downloads.js',
  '/assets/ui/folderpicker.js',
  '/assets/ui/projectops.js',
  '/assets/ui/projects.js',
  '/manifest.webmanifest',
  '/icons/favicon.svg',
  '/icons/icon-192.png',
  '/icons/apple-touch-icon.png',
];
const NETWORK_TIMEOUT_MS = 3000;

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(SHELL))
      .catch(() => undefined)
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

function isShellRequest(url, request) {
  if (url.origin !== self.location.origin) return false;
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/v1/')) return false;
  return request.mode === 'navigate' || url.pathname.startsWith('/assets/') ||
    url.pathname.startsWith('/icons/') || url.pathname === '/manifest.webmanifest';
}

// Network first (so updates arrive at once), falling back to the cached copy when the PC is
// unreachable or slow.
async function networkFirst(request, cacheKey) {
  const cache = await caches.open(CACHE);
  try {
    const response = await Promise.race([
      fetch(request),
      new Promise((_, reject) => setTimeout(() => reject(new Error('timeout')), NETWORK_TIMEOUT_MS)),
    ]);
    if (response && response.ok && response.type === 'basic') cache.put(cacheKey, response.clone());
    return response;
  } catch (err) {
    const cached = await cache.match(cacheKey);
    if (cached) return cached;
    throw err;
  }
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (!isShellRequest(url, request)) return;
  const key = request.mode === 'navigate' ? '/' : url.pathname;
  event.respondWith(networkFirst(request, key));
});
