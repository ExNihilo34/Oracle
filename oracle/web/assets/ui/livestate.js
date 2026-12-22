// Live information (Oracle 3.4): what Settings → Tools says about it. Pure functions without the
// DOM, unit-tested (tests/web/livestate.test.mjs). The part that draws is ui/live.js.
//
// A PC that has it lists "live" in Status.features. GET /api/live/status says whether it is on,
// where Oracle thinks the user is and which units it uses (docs/API.md).

const str = (v) => (typeof v === 'string' ? v : '');

/** Does this PC's Oracle have live information (Status.features)? */
export function liveSupported(status) {
  return Array.isArray(status?.features) && status.features.includes('live');
}

/** The setting "location": how Oracle knows where the user is. */
export const LOCATION_MODES = Object.freeze([
  { value: 'auto', label: 'Find it automatically' },
  { value: 'manual', label: 'I’ll type it' },
  { value: 'off', label: 'Don’t use my location' },
]);

/** The setting "units". */
export const UNIT_CHOICES = Object.freeze([
  { value: 'auto', label: 'Automatic' },
  { value: 'us', label: '°F and miles' },
  { value: 'metric', label: '°C and kilometers' },
]);

/** The longest place the PC keeps (oracle/config.py MAX_LOCATION_PLACE). */
export const MAX_PLACE = 120;
/** How soon the page asks again while the PC is finding the place. */
export const POLL_MS = 1500;
/** ... and how often at most, so a page left open never asks forever. */
export const MAX_POLLS = 20;

/** The words on the page. `host` is "PC" or "Mac": the computer Oracle runs on. */
export const T = Object.freeze({
  heading: 'Live information',
  on: ['Live information', 'In every chat, the model can look up the weather, places near you, the news, the time anywhere, directions, exchange rates, prices and sports scores. Each lookup is shown in the chat.'],
  location: 'Your location',
  place: 'Where you are',
  placeHint: 'A city, an address or a postal code',
  units: ['Units', 'For temperatures and distances.'],
  check: 'Check again',
  checking: 'Checking…',
  finding: 'Finding where you are…',
  offAll: 'Live information is off.',
  modeDesc: {
    auto: 'Oracle finds the town your internet connection is in. For places near you, type your address instead: it is more exact.',
    manual: 'Oracle uses the place you type here. An address gives the best results for places near you.',
    off: 'The model asks for a place when it needs one.',
  },
  // On another device than the PC nothing can be chosen, so the words say what the PC uses: its
  // own place, for every device (a phone that travels is somewhere else).
  modeDescAway: {
    auto: 'Oracle uses one location for every device. When you are somewhere else, say where in your message.',
    manual: 'Oracle uses one location for every device. When you are somewhere else, say where in your message.',
    off: 'Oracle doesn’t use a location. The model asks for a place when it needs one.',
  },
  services: (host, here = true) => `Lookups go straight from ${here ? `this ${host}` : `the ${host} running Oracle`} to free public services, with no account: Open-Meteo and the US National Weather Service (weather), OpenStreetMap, Photon, Wikipedia, Zippopotam, OSRM and BigDataCloud (places, postal codes and directions), Transitous (buses, trains and ferries), Bing News and Google News (headlines), ESPN (scores), Frankfurter, ExchangeRate-API, Coinbase, CoinGecko and Yahoo Finance (money). A service sees what was asked for, such as a place or a team, and your internet address, as when you browse. Finding your location automatically asks one more service (ipwho.is, or GeoJS, ipapi.is, ifconfig.co or ipinfo.io when it doesn’t answer) which town your connection is in. With a Google Maps key of your own (below), places, travel times and public transport come from Google Maps first.`,
  needs: 'Needs a model that can use tools and a context size of 12K or more. Project chats and threads don’t use it.',
  pcOnly: (host) => `You can change these on the ${host} running Oracle.`,
  linked: (name) => `The chats shown here are kept on ${name || 'another machine'}, so they use its location and its settings for live information, not these.`,
});

/** The line under "Your location" for a way of finding it. `here`: the page is on the PC itself. */
export function modeText(mode, here = true) {
  const known = LOCATION_MODES.some((m) => m.value === mode) ? mode : 'auto';
  return (here ? T.modeDesc : T.modeDescAway)[known];
}

/**
 * Whether live information is on, and how the place is found, as the page shows them: {on, mode}.
 * The PC's own page goes by its settings, which change there first. Another device can't change
 * them, and its copy may be older than what the PC just said it uses (`live`, GET
 * /api/live/status), so there the PC's word counts.
 */
export function inUse(live, settings, here = true) {
  const known = (mode) => LOCATION_MODES.some((m) => m.value === mode);
  const mine = known(settings?.location) ? settings.location : 'auto';
  if (here || !live || typeof live !== 'object') return { on: settings?.liveInfo === true, mode: mine };
  const on = live.enabled === true;
  return { on, mode: on && known(live.mode) ? live.mode : mine };
}

/**
 * The setting locationPlace as the PC stores it: on one line, single spaces. null when it is too
 * long to keep (the page then marks the box instead of sending it).
 */
export function cleanPlace(text) {
  const words = str(text).split(/\s+/).filter(Boolean).join(' ');
  return words.length <= MAX_PLACE ? words : null;
}

/**
 * What the page says about where the user is: {text, dot}. `live` is GET /api/live/status;
 * dot is "ok" (a place is in use), "warn" (none, and something can be done about it), "pulse"
 * (the PC is looking) or "" (nothing to flag).
 */
export function locationView(live) {
  const st = live && typeof live === 'object' ? live : {};
  const mode = LOCATION_MODES.some((m) => m.value === st.mode) ? st.mode : 'auto';
  const place = str(st.place).trim();
  const message = str(st.message).trim();
  if (st.enabled === false) return { text: T.offAll, dot: '' };
  if (mode === 'off') return { text: message || T.modeDesc.off, dot: '' };
  if (st.ok === true && place) return { text: [place, message].filter(Boolean).join(' · '), dot: 'ok' };
  if (st.looking === true) return { text: T.finding, dot: 'pulse' };
  return { text: message || T.finding, dot: 'warn' };
}

/** The second line of the Units row: which units "Automatic" means right now ("" otherwise). */
export function unitsLine(live, settings) {
  const now = str(live?.unitsNow).trim();
  const choice = str(settings?.units) || 'auto';
  return choice === 'auto' && now ? `${T.units[1]} Now: ${now}.` : T.units[1];
}

/** Should the page ask the PC again soon (it is still finding the place)? */
export function stillLooking(live, polls = 0) {
  return live?.looking === true && polls < MAX_POLLS;
}

/** Is this machine showing another machine's chats (Status.sync)? Then its name, else "". */
export function linkedHome(status) {
  const sync = status?.sync;
  if (!sync || typeof sync !== 'object' || sync.state !== 'linked') return '';
  return str(sync.name).trim() || 'another machine';
}
