// Appearance (Oracle 3.0): how the chat looks on this device. Settings → Appearance.
//  * Text size of the conversation: Small (15 px), Default (16 px) or Large (18 px).
//  * Chat width: Standard (768 px, as before) or Wide (960 px) on a big screen.
//  * Long code lines: scroll sideways (as before) or wrap onto the next line.
// Each device keeps its own choice (localStorage): a phone and a big monitor want different
// things. The choices are classes on <html> that app.css turns into the --fs-msg and --content-w
// tokens and the code blocks' wrapping, so nothing else in the page needs to know about them.
//
// No DOM needed to read or change the choices: tests/web/polish.test.mjs runs it with stand-ins.

export const THEMES = Object.freeze([
  { value: 'matrix', label: 'Matrix', color: '#030705' },
  { value: 'paper', label: 'Light', color: '#faf9f5' },
  { value: 'dark', label: 'Dark', color: '#262624' },
  { value: 'blue', label: 'Blue', color: '#050c17' },
]);
export const TEXT_SIZES = Object.freeze([
  { value: 'small', label: 'Small' },
  { value: 'default', label: 'Default' },
  { value: 'large', label: 'Large' },
]);
export const CHAT_WIDTHS = Object.freeze([
  { value: 'standard', label: 'Standard' },
  { value: 'wide', label: 'Wide' },
]);
export const CODE_WRAPS = Object.freeze([
  { value: 'scroll', label: 'Scroll' },
  { value: 'wrap', label: 'Wrap' },
]);
const DEFAULTS = Object.freeze({ theme: 'matrix', textSize: 'default', chatWidth: 'standard', codeWrap: 'scroll' });
const CHOICES = { theme: THEMES, textSize: TEXT_SIZES, chatWidth: CHAT_WIDTHS, codeWrap: CODE_WRAPS };
// Begin the new palette on Matrix once. Keep the legacy key intact for older
// builds, and keep this key stable across upgrades so later choices stick.
const KEY = (name) => name === 'theme' ? 'oracle.theme.v2' : `oracle.${name}`;
const themeFor = (value) => THEMES.find(t => t.value === value) || THEMES[0];

function defaultStore() {
  try { return globalThis.localStorage || null; } catch { return null; }
}

/** The choices of this device. Unknown values fall back to their defaults. */
export function appearance(store = defaultStore()) {
  const out = { ...DEFAULTS };
  for (const name of Object.keys(DEFAULTS)) {
    let v = null;
    try { v = store?.getItem(KEY(name)); } catch { v = null; }
    if (CHOICES[name].some((c) => c.value === v)) out[name] = v;
  }
  return out;
}

/** The <html> classes for a set of choices. */
export function appearanceClasses(a) {
  const cls = ['theme-' + themeFor(a.theme).value];
  if (a.textSize === 'small') cls.push('text-small');
  if (a.textSize === 'large') cls.push('text-large');
  if (a.chatWidth === 'wide') cls.push('chat-wide');
  if (a.codeWrap === 'wrap') cls.push('code-wrap');
  return cls;
}

const ALL_CLASSES = [...THEMES.map(t => 'theme-' + t.value), 'text-small', 'text-large', 'chat-wide', 'code-wrap'];

/** Put the choices on the page (root = document.documentElement). */
export function applyAppearance(root = globalThis.document?.documentElement, a = appearance()) {
  if (!root) return;
  const want = new Set(appearanceClasses(a));
  for (const c of ALL_CLASSES) root.classList.toggle(c, want.has(c));
  const meta = root.ownerDocument?.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = themeFor(a.theme).color;
}

/**
 * Change a theme, text size, chat width or code wrapping preference on this device.
 * Returns the choices as they are now. An unknown value is ignored.
 */
export function setAppearance(name, value, { store = defaultStore(), root = globalThis.document?.documentElement } = {}) {
  if (!Object.prototype.hasOwnProperty.call(CHOICES, name) || !CHOICES[name].some((c) => c.value === value)) return appearance(store);
  try {
    if (value === DEFAULTS[name]) store?.removeItem(KEY(name));
    else store?.setItem(KEY(name), value);
  } catch { /* private mode: it lasts as long as the page */ }
  const a = { ...appearance(store), [name]: value };
  applyAppearance(root, a);
  if (name === 'codeWrap') syncWrapButtons(root);
  return a;
}

// ---- the Wrap button of each code block (markdown.js draws it) ---------------------------------

/** Whether one code block wraps its long lines now: its own choice (data-wrap) or this device's. */
function blockWraps(block, root) {
  const own = block.dataset.wrap;
  if (own === 'on') return true;
  if (own === 'off') return false;
  return root.classList.contains('code-wrap');
}

/** The Wrap buttons say what their blocks do (after the device's choice changed). */
function syncWrapButtons(root) {
  const doc = root?.ownerDocument;
  if (!doc) return;
  for (const btn of doc.querySelectorAll('.md-code-wrap')) {
    const block = btn.closest('.md-code');
    if (block) btn.setAttribute('aria-pressed', String(blockWraps(block, root)));
  }
}

/** One listener for every code block in the page, wherever it is drawn (chats, projects, artifacts). */
export function initCodeBlocks(doc = globalThis.document) {
  if (!doc) return;
  doc.addEventListener('click', (e) => {
    const btn = e.target.closest?.('.md-code-wrap');
    if (!btn) return;
    const block = btn.closest('.md-code');
    if (!block) return;
    const root = doc.documentElement;
    const wraps = !blockWraps(block, root);
    // (Back to the device's own choice drops the block's: it then follows a later change.)
    if (wraps === root.classList.contains('code-wrap')) delete block.dataset.wrap;
    else block.dataset.wrap = wraps ? 'on' : 'off';
    btn.setAttribute('aria-pressed', String(wraps));
  });
}
