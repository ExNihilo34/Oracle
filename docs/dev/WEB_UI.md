# Oracle web app (oracle/web)

One web app serves three places: the Edge app window on the PC, a normal browser, and the iPhone
Home Screen. Plain HTML/CSS/JS (ES2020 modules), no build step, no frameworks, no CDN, no remote
fonts. Files:

```
oracle/web/index.html
oracle/web/manifest.webmanifest
oracle/web/sw.js                 (tiny: caches the app shell for instant start; never caches /api or /v1)
oracle/web/assets/app.css
oracle/web/assets/app.js         (entry; imports the modules below)
oracle/web/assets/api.js         (fetch + SSE helpers, auth, reconnect)
oracle/web/assets/markdown.js    (safe markdown renderer, see below)
oracle/web/assets/rain.js        (Matrix digital rain canvas)
oracle/web/assets/ui/*.js        (components: sidebar, chat, composer, model picker, settings, pairing, toasts)
oracle/web/icons/*               (icon-192.png, icon-512.png, apple-touch-icon.png (180), favicon.svg, mask-icon)
```

## Look: Matrix

* Background near-black `#020703`, panels `#05100a` / `#081a0f`, borders `#0f3d1f`.
* Primary phosphor green `#00ff41` (accents, focus rings, send button, links), mid green `#00c03a`,
  dim `#008f11`, deep `#003b00`. Body text on dark: soft green-white `#c9f7d2` (readable for long
  answers; pure neon only for accents). Muted text `#6fae7f`. Errors `#ff5f56` style but tinted.
* Font: UI chrome and headings in a monospace stack (`"Cascadia Mono", "Cascadia Code", Consolas,
  "SF Mono", ui-monospace, Menlo, monospace`); message bodies in a clean sans stack (`"Segoe UI
  Variable", "Segoe UI", -apple-system, system-ui, sans-serif`) at 16px/1.65 so long answers are
  comfortable. Code blocks monospace.
* Subtle glow (`text-shadow`/`box-shadow` with green at low alpha) on the logo, focused composer
  and primary buttons only. Thin green scrollbars. Optional CRT scanline overlay at very low
  opacity on the welcome screen only.
* Digital rain (`rain.js`, `<canvas>`): falling half-width katakana + digits in green, head glyph
  brighter; shown full-screen behind the welcome screen, pairing screen and loading screen at
  ~25% opacity; pauses when the tab is hidden; disabled when `prefers-reduced-motion` or when
  Settings → "Digital rain" is off. ≤ 30 fps, devicePixelRatio aware, cheap on phones.
* Logo: an "O" ring made of glowing green with a small vertical rain streak through it (SVG,
  in `icons/favicon.svg`, also inline in the sidebar header next to the word "ORACLE" in
  letter-spaced monospace). Must not resemble Anthropic/Claude marks.
* Dark only; respects `prefers-reduced-motion` and `prefers-contrast: more` (stronger borders).

## Layout and behaviour: modeled on the Claude app

Desktop (≥ 900 px):
* **Left sidebar** (260 px, collapsible with a button and `Ctrl+B`/`Cmd+B`; collapsed state
  remembered): logo + "ORACLE" at top, **New chat** button (`Ctrl+Shift+O` / `Cmd+Shift+O`),
  a search box filtering chat titles, **Starred** section, then **Recents** grouped by Today,
  Yesterday, Previous 7 days, Previous 30 days, Older. Each row: title (ellipsis), a pulsing dot
  when that chat is generating, and a "…" menu on hover (Star/Unstar, Rename, Delete with confirm).
  Bottom: a status card (model name + state dot + hardware summary, click = model picker) and a
  **Settings** button (gear) with the user's initial.
* **Main column** (max width ~768 px, centered):
  * Top bar: chat title (click to rename inline) with a dropdown (Star, Rename, Delete), and on the
    right the connection/remote indicator.
  * **Empty state / new chat**: digital rain behind, a centered greeting in monospace with a
    blinking cursor typed in once ("Good evening, Jake." using Settings.userName and local time;
    "Wake up, Neo…" easter egg only if userName is "Neo"), the composer centered under it, and 3-4
    suggestion chips ("Explain a concept", "Write code", "Summarize text", "Brainstorm ideas") that
    prefill the composer.
  * **Conversation**: user messages in a rounded bubble (panel color, right-aligned, max 80%
    width, images shown as thumbnails above the text); assistant messages full-width, no bubble,
    rendered markdown, with a small model label above the first reply that used a different model.
    Under each assistant message (visible on hover on desktop, always on touch): Copy, Retry (last
    message only), and a quiet stats line ("42 tok/s · 1,204 tokens · Gemma 4 12B").
    A **Thinking** block (collapsed by default, header "Thought for 12s" or "Thinking…" with an
    animated shimmer while it streams; click to expand; content in muted monospace).
    While streaming: a blinking block cursor at the end of the text; auto-scroll only if the user
    is already at the bottom; a "↓" jump-to-bottom button otherwise.
    Errors: an inline notice under the reply with a Retry button. "Stopped" shown quietly.
  * **Composer** (bottom, sticky; centered on the empty state): rounded rectangle with a glow on
    focus; auto-growing textarea (max ~40% of viewport) with placeholder "How can I help you
    today?"; bottom row: **+** button (attach images; only enabled when the current model has
    vision; also drag & drop and paste images; previews with ✕; images are downscaled in the browser
    to max 1600 px JPEG/PNG before upload), the **model picker** button (current model name +
    chevron) on the right next to the **Send** button (green circle with an up arrow; becomes a
    **Stop** square while generating). Enter sends, Shift+Enter new line (configurable), `Esc`
    stops. Disabled send with a hint when there is no model. If the model is still loading, sending
    is allowed: the message shows immediately and the reply starts when the model is ready (the
    server waits); the composer shows "Loading Gemma 4 12B… 64%".
* **Model picker** (popover above the composer button, like Claude's): list of installed models,
  each with name, a one-line detail ("Q4_K_M · 7.3 GB · fits your GPU" from fit/fitText), the
  current one checked, a spinner/progress on the loading one. Selecting switches immediately
  (POST /api/models/select) and shows progress in the button. Footer items: "Get more models…"
  (opens Settings → Models → Download tab) and "Unload (free GPU memory)".
* **Settings** (modal dialog with left tabs on desktop; full-screen sheet with a list on phones):
  * **General**: your name, open chat at startup, start with Windows, open as app window vs
    browser, Enter to send, digital rain on/off.
  * **Models**: installed list (rename-free; shows size, quant, fit, state; per-model settings
    sheet: context size select [Auto, 4K, 8K, 16K, 32K, 64K, 128K, Max], GPU layers [Auto, All,
    number], thinking [Auto, On, Off], temperature/top-p/top-k/min-p sliders with "Default"
    reset, system prompt, vision toggle when available; Delete for downloaded models), model folders
    (add path text field, remove, "Rescan"), and a **Download** tab showing the catalog with
    fit badges ("Runs great on your GPU", "Runs, partly on CPU", "Too big for this PC") and a
    Download button with progress bars from `Status.downloads`, plus a field to paste any Hugging Face
    `user/repo:QUANT`.
  * **Connect iPhone**: big QR code + code `ABCD-EFGH` + expiry countdown + "Generate new code";
    step-by-step text (1. Install Tailscale on PC and iPhone, sign in with the same account. 2.
    Turn on remote access below. 3. Scan this code with the iPhone camera. 4. In Safari tap Share →
    Add to Home Screen). Paired devices list with rename/remove.
  * **Remote access**: mode radio (Off / Tailscale (recommended) / Home Wi-Fi only) with the
    RemoteStatus state, message, URL (copy button) and the actionUrl as a button.
  * **llama.cpp**: installed version + backend, update available badge, "Install / Update" with
    backend choice (Recommended, CUDA, Vulkan, CPU, ...), devices list, VC++ runtime warning with
    download link, Restart server, open classic Llama Chat (PC only).
  * **Logs**: server/app log viewer (monospace, auto-refresh while open, copy button).
  * **About**: version, links to the GitHub repo and docs.
* **First run** (Status.firstRun): a full-screen onboarding over the rain: (1) welcome + detected
  hardware, (2) install llama.cpp (one button, recommended backend preselected, progress), (3) pick
  a model: models found on disk, or recommended downloads with fit badges, (4) done → chat.
* **Toasts** for transient messages (bottom center), e.g. "Switched to Qwen 3.6 35B".
* **Connection lost** banner when `/api/events` drops; auto-reconnect with backoff; status dot in
  the top bar turns amber/red.

Phone (< 900 px): sidebar becomes a slide-over drawer (hamburger at top-left, swipe from the left
edge to open, tap outside to close); top bar shows title + new-chat button; composer pinned to the
bottom above the keyboard (use `visualViewport` to keep it visible; `env(safe-area-inset-*)`
padding; `viewport-fit=cover`); 16 px inputs to avoid iOS zoom; tap targets ≥ 44 px; message
actions always visible; settings as a full-screen sheet.

## Behaviour details

* State comes from `GET /api/events` (status) + REST calls. Chat streams use `GET
  /api/chats/{id}/stream` via `fetch` + ReadableStream parsing of SSE (so cookies/Bearer work the
  same) and resume automatically after network hiccups or when the app returns to the foreground
  (`visibilitychange`).
* Routing with the URL hash: `#/chat/<id>`, `#/new`, `#/settings/<tab>`; `#pair=CODE` triggers
  pairing. Back button works.
* Pairing screen (when `/api/auth` says not authenticated): rain background, logo, a code input
  (auto-uppercase, accepts with/without dash), device name prefilled ("iPhone" / "Browser"), and
  a Connect button; on success go to chat. If the URL had `#pair=CODE`, pair automatically and then
  show a hint "Tip: tap Share → Add to Home Screen to use Oracle like an app" on iOS Safari (not
  standalone). Keep `#pair=CODE` in the URL until the first chat loads so that "Add to Home Screen"
  captures it (the home-screen app has separate storage and pairs itself with the same code).
* Markdown (`markdown.js`): escape ALL HTML first, then render: headings, paragraphs, bold,
  italic, strikethrough, inline code, fenced code blocks (language label + Copy button; light
  keyword highlighting for common languages is optional), block quotes, ordered/unordered/task
  lists (nested), tables (GFM), horizontal rules, links (only http/https/mailto; `target=_blank
  rel=noopener noreferrer`), autolinks. Incremental-friendly: re-render the message on each
  animation frame while streaming (throttled), never `innerHTML` raw model text. Math: render
  `$...$`/`$$...$$` as monospace code (no library). Unit-testable as an ES module exporting
  `renderMarkdown(text) -> htmlString`.
* Accessibility: semantic landmarks, focus-visible rings, aria-live polite region for the
  streaming reply's completion, labelled buttons, keyboard navigable menus, contrast ≥ 4.5:1.
* PWA: manifest (`name` "Oracle", `short_name` "Oracle", `display` "standalone", `background_color`
  and `theme_color` `#020703`, icons 192/512 + maskable) WITHOUT `start_url` (so a Home Screen
  install keeps the current URL incl. `#pair=`), `apple-touch-icon`, `apple-mobile-web-app-title`,
  `theme-color` meta, `viewport-fit=cover`.
* CSP-friendly: no inline scripts or inline event handlers (the server sends
  `default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'`).
* Performance: first paint < 300 ms on the PC; no layout shift when the model status changes;
  virtualize nothing (chats are small) but render long chats incrementally.
