// Google (Oracle 3.6): what Settings → Tools says about the owner's Google account and Google Maps
// key. Pure functions without the DOM, unit-tested (tests/web/googlestate.test.mjs). The part that
// draws is ui/google.js.
//
// A PC that has it lists "google" in Status.features. GET /api/google/status says how it stands
// (docs/API.md); it never holds a secret.

const str = (v) => (typeof v === 'string' ? v : '');

/** Does this PC's Oracle have the Google part (Status.features)? */
export function googleSupported(status) {
  return Array.isArray(status?.features) && status.features.includes('google');
}

/** The products, with the setting that lets chats use each. */
export const PRODUCTS = Object.freeze([
  { id: 'mail', setting: 'googleMail', label: 'Gmail', desc: 'Search and read your email, write, reply and forward, and archive, label or trash it.' },
  { id: 'calendar', setting: 'googleCalendar', label: 'Google Calendar', desc: 'See what is planned, add and change events, and answer invitations.' },
  { id: 'drive', setting: 'googleDrive', label: 'Google Drive', desc: 'Find and read your files, and save new documents, spreadsheets and text files.' },
]);

/** The pages the steps lead to. */
export const LINKS = Object.freeze({
  guide: 'https://github.com/ExNihilo34/Oracle/blob/main/docs/GOOGLE.md',
  clients: 'https://console.cloud.google.com/auth/clients',
});
/** How soon the page asks again while Oracle waits for Google's page to be finished. */
export const POLL_MS = 1500;
/** The largest file the page sends as Google's client file (the real one is under 1 KB). */
export const MAX_CLIENT_BYTES = 20000;

export const T = Object.freeze({
  heading: 'Google',
  account: 'Google account',
  intro: 'Sign in once, and chats can use your Gmail, Google Calendar and Google Drive. Oracle shows you every email, event and file it sends, saves, changes or deletes. Permissions decide whether it asks first.',
  setup: 'Google asks you to make a free key file of your own first. It takes about ten minutes, once.',
  steps: [
    'Follow the guide to make the file on Google’s website.',
    'Choose the file you downloaded here.',
    'Sign in on Google’s page and tick every box.',
  ],
  guide: 'Open the guide',
  choose: 'Choose the file',
  other: 'Use another file',
  signIn: 'Sign in with Google',
  again: 'Sign in again',
  signOut: 'Sign out',
  signOutAsk: ['Sign out of Google?', 'Chats can’t use your Gmail, Calendar and Drive any more until you sign in again. Nothing in your Google account changes.'],
  waiting: 'Finish signing in on Google’s page in your browser…',
  openPage: 'Google’s page didn’t open? Open it here',
  ready: 'The file is added. Now sign in.',
  notAllowed: 'Not allowed on Google’s page. Sign in again and tick its box to use it.',
  maps: 'Google Maps key (optional)',
  mapsDesc: 'Adds ratings, opening hours and live traffic. Directions and places work without it. Google wants a payment card on file for a key; Oracle stops each month before Google’s free amount is used up.',
  mapsHint: 'Paste the key here',
  mapsSave: 'Save',
  mapsRemove: 'Remove',
  mapsKept: 'A key is saved. For safety it isn’t shown again.',
  privacy: (host) => `The sign-in is kept only on this ${host}, and Oracle talks to Google directly. What a chat reads from your account goes to your own model, not to another company.`,
  needs: 'Needs a model that can use tools and a context size of 16K or more. Project chats and threads don’t use it.',
  pcOnly: (host) => `You can set up Google on the ${host} running Oracle.`,
  linked: (name) => `The chats shown here are kept on ${name || 'another machine'}. Set up Google there, not here.`,
});

/** Where things stand: "none" (no file yet), "client" (file, not signed in), "waiting" or "in". */
export function stage(st) {
  if (st?.waiting === true) return 'waiting';
  if (st?.signedIn === true) return 'in';
  return st?.client === true ? 'client' : 'none';
}

/** The line that says so: {text, dot}. */
export function accountView(st) {
  const problem = str(st?.problem).trim();
  const at = stage(st);
  if (at === 'waiting') return { text: T.waiting, dot: 'pulse' };
  if (problem) return { text: problem, dot: 'warn' };
  if (at === 'in') return { text: str(st.email) ? `Signed in as ${st.email}` : 'Signed in', dot: 'ok' };
  return at === 'client' ? { text: T.ready, dot: '' } : { text: T.setup, dot: '' };
}

/** What stands under a product's name: what it does, or that Google's page did not allow it. */
export function productText(st, product) {
  return stage(st) === 'in' && st?.allowed?.[product.id] !== true ? T.notAllowed : product.desc;
}

/** "This month: 12 of 900 place searches, 3 of 4,500 routes." ("" without a key). */
export function usageLine(st) {
  if (st?.mapsKey !== true) return '';
  const part = (kind, words) => {
    const u = st.mapsUsage?.[kind];
    return Number.isInteger(u?.used) && Number.isInteger(u?.limit) ? `${u.used.toLocaleString('en-US')} of ${u.limit.toLocaleString('en-US')} ${words}` : '';
  };
  const parts = [part('places', 'place searches'), part('routes', 'routes')].filter(Boolean);
  return parts.length ? `This month: ${parts.join(', ')}.` : '';
}

/** Google's page, only when it really is one: the page makes a link of it. */
export function pageUrl(url) {
  return str(url).startsWith('https://accounts.google.com/') ? url : '';
}
