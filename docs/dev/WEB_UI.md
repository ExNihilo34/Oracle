# Oracle web app (oracle/web)

One web app serves three places: the Edge app window on the PC, a normal browser, and the iPhone
Home Screen. Plain HTML/CSS/JS (ES2020 modules), no build step, no frameworks, no CDN, no remote
fonts. Files:

```
oracle/web/index.html
oracle/web/manifest.webmanifest
oracle/web/sw.js                 (small: caches the app shell for instant start, one version at a time, see
                                  "Service worker" below; never caches /api or /v1)
oracle/web/assets/app.css        (design tokens at the top as CSS custom properties, see below)
oracle/web/assets/app.js         (entry; imports the modules below)
oracle/web/assets/api.js         (fetch + SSE helpers, auth, reconnect)
oracle/web/assets/markdown.js    (safe markdown renderer, see below)
oracle/web/assets/rain.js        (the background animation: sign-in, setup and the main pane)
oracle/web/assets/icons.js       (one consistent inline-SVG icon set)
oracle/web/assets/ui/*.js        (components: sidebar, chat, composer, model picker, settings, pairing, toasts;
                                  toolsmenu.js: the "+" menu and the tool pills; steps.js: the work row,
                                  Sources, notices and citation links of replies that used tools;
                                  projects.js: the Projects pages, their dialogs and the file-on-chat
                                  dialog; projectops.js: their words, helpers, API calls and the
                                  upload queue; screenbar.js: screen control (the "+" menu row and
                                  its pill, the cover, the banner, screenshots, its Settings section)
                                  over screenstate.js (what the page knows about it);
                                  access.js, paircode.js, projectops.js, screenstate.js and the top half of steps.js
                                  have no DOM and are unit-tested in tests/web/)
oracle/web/icons/*               (icon-192.png, icon-512.png, icon-maskable-512.png, apple-touch-icon.png (180),
                                  favicon-32.png, favicon.svg, tray.png)
```

## Design direction: modern, clean, understated, professional

**The top priority is that Oracle looks like a professionally designed product**, on the level of
the Claude app, Linear or Raycast: calm, precise, consistent and quiet. The Matrix theme is a
*nod*, not a costume. It shows up in four restrained places only:

1. The **accent colour**: a soft phosphor green, used sparingly (send button, focus ring, the
   current-model check, links, small status dots). Never large green areas, never neon text.
2. The **logo**: a minimal geometric ring with a short vertical "falling glyph" stroke.
3. **Small monospace details**: the wordmark, metadata (stats line, quant/size labels, code
   language labels, keyboard hints). Everything else uses the system sans font.
4. A **background animation** of falling glyphs behind the sign-in (pairing) and first-run setup
   screens and, since 2.1, behind the main pane, plus a brief "decode" reveal of the greeting on a
   new chat. Very faint by default ("Quiet"); the owner can turn it up to "Full" or off. It never
   runs behind text (see "Background animation" below).

Not allowed: glows, text-shadows, neon outlines, CRT scanlines, gradients on text, green body text,
heavy borders, busy textures, emoji in the UI chrome, novelty easter eggs, all-caps headings.

Principles: generous whitespace; one clear primary action per screen; hierarchy through size,
weight and the three text greys rather than colour; everything aligned to a 4 px grid; consistent
radii and icon stroke widths; every interactive element has hover, active, focus-visible and
disabled states; every view has designed loading, empty and error states (no blank panels, no raw
error text, no layout jumps).

## Design tokens (shared with the iPhone app)

Dark appearance only. Define these as CSS custom properties on `:root` and use nothing else.

| Token | Value | Use |
| --- | --- | --- |
| `--bg` | `#0d0f0e` | main column background |
| `--sidebar` | `#111412` | sidebar / drawer background |
| `--surface` | `#161a17` | composer, user bubbles, cards, inputs |
| `--surface-raised` | `#1b201c` | menus, popovers, dialogs, toasts |
| `--code-bg` | `#0a0c0b` | code blocks |
| `--hover` | `rgba(255,255,255,0.05)` | hover fill |
| `--active` | `rgba(255,255,255,0.08)` | pressed / selected fill |
| `--border` | `rgba(255,255,255,0.08)` | hairlines, dividers, card borders |
| `--border-strong` | `rgba(255,255,255,0.14)` | focused composer, inputs on hover |
| `--text` | `#e8ece9` | primary text (16:1 on bg) |
| `--text-secondary` | `#a7b0aa` | secondary text, icons (8.6:1) |
| `--text-tertiary` | `#828d86` | placeholders, timestamps, section labels (5.6:1) |
| `--accent` | `#3dd68c` | primary actions, focus, links, "on" states |
| `--accent-hover` | `#5fe0a2` | |
| `--accent-pressed` | `#2fbf7a` | |
| `--accent-subtle` | `rgba(61,214,140,0.12)` | selected item tint, badges |
| `--on-accent` | `#06140d` | icons/text on an accent fill |
| `--focus-ring` | `0 0 0 2px var(--bg), 0 0 0 4px rgba(61,214,140,0.6)` | `:focus-visible` only |
| `--warning` | `#e5b454` | loading / "runs partly on CPU" |
| `--danger` | `#f07a72` | errors, destructive actions |

* **Type**: sans `-apple-system, BlinkMacSystemFont, "Segoe UI Variable Text", "Segoe UI",
  system-ui, sans-serif`; mono `ui-monospace, "Cascadia Mono", "SF Mono", Menlo, Consolas,
  monospace`. Scale: 12 / 13 / 14 / 15 / 16 / 20 / 24 / 30 px. UI text 14 px; message text 16 px
  with line-height 1.65; headings in messages 20/17/16 px weight 600; greeting 30 px weight 500
  with letter-spacing -0.01em. Weights 400/500/600 only. `font-feature-settings: "tnum"` for
  numbers that change (progress, stats). `-webkit-font-smoothing: antialiased`.
* **Spacing** (4 px grid): 4, 8, 12, 16, 20, 24, 32, 48, 64.
* **Radii**: 6 (small buttons, inline code), 8 (rows, inputs, chips), 12 (menus, cards, code
  blocks), 16 (dialogs), 22 (composer), 999 (pills, round buttons).
* **Elevation**: only menus, popovers, dialogs and toasts are elevated: `--surface-raised`,
  1 px `--border`, shadow `0 12px 32px rgba(0,0,0,0.45), 0 2px 6px rgba(0,0,0,0.3)`. The composer
  gets a soft `0 4px 20px rgba(0,0,0,0.25)`. Nothing else has a shadow.
* **Motion**: hovers 120 ms, menus/popovers 160 ms (fade + 4 px rise), drawer/dialog 220 ms,
  easing `cubic-bezier(0.2, 0, 0, 1)`. All non-essential motion off under
  `prefers-reduced-motion`.
* **Icons**: one hand-drawn inline SVG set in `icons.js` (24 px viewBox, 1.75 px stroke,
  round caps/joins, `currentColor`), shown at 16 or 18 px. Consistent, no mixing styles.
* **Scrollbars**: thin (8 px), transparent track, thumb `rgba(255,255,255,0.12)`, appears on hover.
* `prefers-contrast: more`: borders use `--border-strong`, tertiary text becomes secondary.

## Brand

* **Logo mark**: a thin, perfectly round ring (stroke ≈ 9% of the size) in `--accent`, with a
  short vertical stroke that enters through the top of the ring and fades out downward (like one
  falling glyph). Flat, no glow, no gradients except that one fade. Original design; must not
  resemble Anthropic/Claude marks. In `icons/favicon.svg` and inline in the sidebar header.
* **Wordmark**: "Oracle" in the mono stack, 15 px, weight 500, `--text`, letter-spacing 0.02em,
  next to an 18 px mark.
* **App icon** (PWA, iOS, Windows .ico, tray): the mark centred on a dark rounded tile
  (`#0d0f0e` to `#131815` subtle top-to-bottom gradient), ring at ~52% of the tile, optically
  centred, crisp at 16 px (simplify the stroke at small sizes; tray icon: ring + stroke only, no
  tile, readable on light and dark taskbars).
* **Background animation** (`rain.js`, `<canvas>`): columns of half-width katakana and digits
  falling in `--accent`. Since 2.1 it runs in the main pane too (the owner asked for it back), in
  two strengths chosen in Settings → Appearance → "Background animation" (Settings → General
  before 3.0; Off / Quiet / Full; the settings `digitalRain` and `rainStrength`, see `rainLevel()`):
  * **Quiet** (the default): sparse, slow, very low alpha (overall ≈ 6–8% visibility), heads only
    slightly brighter.
  * **Full**: denser and faster, clear trails with a bright head, as in the film. Still flat: no
    glow, no blur.

  The rule that does not bend: **text is never drawn over moving glyphs.** A CSS mask on the canvas
  keeps the animation out from behind content:
  * pairing screen and first-run setup: a radial mask behind the centred card; in setup, a tall
    column, the mask covers the whole column, and under 760 px (phones) the animation is not shown;
  * new-chat screen (`.main.is-empty`): a radial mask around the greeting, message box and chips;
    on a phone the animation keeps to the top and bottom of the screen;
  * a conversation: only the side margins, outside the text column (`--content-w` plus a soft
    64 px edge); under 1100 px, where there are no margins, it is not shown.

  The canvas sits under everything in `.main` (`z-index: -1` inside `isolation: isolate`), below
  the top bar. ≤ 24 fps, devicePixelRatio aware, pauses when the page is hidden. Off under
  `prefers-reduced-motion` whatever the setting. The page keeps the level in `localStorage`
  (`digitalRain`, `rainStrength`) so the sign-in screen can show it before the settings load.
* **Greeting decode**: on a new chat the greeting's characters resolve from random glyphs into
  the final text once, left to right, within ~450 ms (mono glyphs during the scramble, final text
  in the sans font). Instant when reduced motion is on.

## Layout and behaviour: modeled on the Claude app

Desktop (≥ 900 px):
* **Left sidebar** (272 px, `--sidebar`, separated from the main column by background tone, not a
  border; collapsible with a button and `Ctrl+B`/`Cmd+B`; collapsed state remembered): mark +
  wordmark at top with the collapse button on the right, **New chat** row (icon + label, shortcut
  `Ctrl+Shift+O` / `Cmd+Shift+O` shown as a mono hint on hover), a compact search field filtering
  chat titles (since 3.0 with a quiet `Ctrl K` / `⌘ K` hint at its right end for the quick jump,
  hidden while the field has focus or text, on phones and without a mouse), **Starred** section, then **Recents** grouped by Today, Yesterday, Previous 7 days,
  Previous 30 days, Older (section labels 12 px weight 500 `--text-tertiary`). Rows: 34 px high,
  radius 8, 14 px title in `--text-secondary` (current chat: `--active` fill and `--text`),
  ellipsis, a small pulsing accent dot when that chat is generating, and a "…" button revealed on
  hover/focus opening a menu (Star/Unstar, Rename, Delete with a confirm dialog). Bottom: a quiet
  status row (Oracle's logo as the state, 16 px, see below; model name, hardware summary in 12 px tertiary; click = model
  picker) and an account/settings row (circle with the user's initial, name, gear icon).
* **Main column** (content max width `--content-w`: 768 px, or 960 px with Settings → Appearance →
  Chat width → Wide; centered):
  * Top bar (52 px, no border; a hairline appears only once content scrolls under it): chat title
    (14 px, weight 500; click to rename inline) with a chevron menu (Star, Rename, Move to
    project…, Download as Markdown, Delete); on the
    right a small connection indicator (only visible when not perfectly connected, or as a remote
    badge when signed in from another device).
  * **New chat / empty state**: the background animation around the edges, never behind the
    block itself. Vertically centred block (slightly above
    centre): 28 px logo mark, greeting "Good evening, Alex" (Settings.userName and local time;
    "Good evening" alone if no name) with the decode reveal, the composer under it (max width
    680 px), and 4 suggestion chips below ("Explain a concept", "Write code", "Summarize text",
    "Brainstorm ideas"; each with a 16 px icon, 13 px `--text-secondary`, 1 px `--border`, radius
    999, hover `--hover`) that prefill the composer.
  * **Conversation**: user messages in a `--surface` bubble (radius 18, padding 10/16, right-
    aligned, max 80% width, images as rounded thumbnails above the text); assistant messages
    full-width, no bubble, rendered markdown, with a small 12 px model label above the first reply
    after a model change. Under each assistant message (visible on hover on desktop, always on
    touch): icon buttons Copy and Retry (last message only) with tooltips, and a 12 px mono
    `--text-tertiary` stats line ("42 tok/s · 1,204 tokens · Gemma 4 12B").
    **Thinking** block above the answer: a single row "Thinking…" (with a gentle text shimmer
    while streaming) or "Thought for 12 s" with a chevron; collapsed by default; expanded content
    in 14 px `--text-secondary` with a 2 px `--border-strong` left rule.
    While streaming: a small 8 px accent dot that pulses gently at the end of the text (no block
    cursor); auto-scroll only if the user is already at the bottom; otherwise a round "↓" button
    (surface-raised, 32 px) above the composer.
    Errors: an inline notice under the reply (`--danger` icon, plain sentence, Retry button).
    "Stopped" shown quietly as tertiary text. A reply the PC marks `truncated` (the model's
    context filled up in the middle of it) is a normal reply with one quiet line under it
    (13 px `--text-secondary`, no icon, no alert role): "This reply was cut off because the chat
    reached the model’s context size. Start a new chat or raise the context size in the model’s
    settings."
  * **Composer** (bottom, sticky; centred on the empty state): `--surface`, 1 px `--border`, radius
    22, soft shadow; on focus the border becomes `--border-strong` (no glow, no ring around the
    whole composer). Auto-growing textarea (max ~40% of viewport, 16 px) with placeholder "How
    can I help you today?". Bottom row: **+** icon button (attach images; only enabled when the
    current model has vision, otherwise a tooltip explains why; also drag & drop with a dashed
    accent drop overlay, and paste; previews as 56 px rounded thumbnails with a ✕; images are
    downscaled in the browser to max 1600 px JPEG/PNG before upload); on the right the **model
    picker** button (13 px model name + chevron, ghost style; the one thing in the bar that gives
    way: a long name ends in an ellipsis, at most 200 px on a phone, so Send / Stop is always
    inside the box, down to 320 px with the web search pill and the Thinking button) and the
    **Send** button (32 px
    `--accent` circle, `--on-accent` up-arrow icon; disabled: `--active` fill, tertiary arrow;
    while generating it becomes a **Stop** button: `--text` circle with a dark square). Enter
    sends, Shift+Enter new line (configurable), `Esc` stops. With no model, Send is disabled and a
    one-line hint sits under the composer. If the model is still loading, sending is allowed: the
    message shows immediately and the reply starts when the model is ready (the server waits); a
    slim line under the composer reads "Loading Gemma 4 12B · 64%" with a 2 px progress bar.
    A one-line 12 px tertiary disclaimer under the composer on the empty state only: "Runs
    privately on your PC."
* **Model picker** (popover above the composer button, 340 px, like Claude's): installed models,
  each row with name (14 px, 500) and a detail line (12 px tertiary: "Q4_K_M · 7.3 GB" in mono,
  then "· Fits your GPU" coloured by fit: accent / warning / danger), an accent check on the
  current one, a thin progress bar on the loading one. Selecting switches immediately (POST
  /api/models/select) and shows progress in the button. Footer (separated by a hairline):
  "Get more models…" (opens Settings → Models → Download) and "Unload model (free GPU memory)".
* **Settings** (centred dialog 880 × 640 max on desktop with a 200 px left nav; a full-screen
  sheet with a grouped list on phones). Each page: 20 px title, then groups of rows; each row has
  a label (14 px), an optional description (13 px secondary) and the control right-aligned
  (switch, select, segmented control, button); rows separated by hairlines. Switches 36 × 20,
  accent when on. Buttons: primary (accent fill), secondary (`--surface` + border), ghost, and
  destructive (danger text; danger fill only inside confirm dialogs).
  * **General**: your name, open chat at startup, start with Windows, open as app window vs
    browser, Enter to send, background animation (Off / Quiet / Full).
  * **Models**: installed list (size, quant, fit, state; per-model settings sheet: context size
    select [Auto, 4K, 8K, 16K, 32K, 64K, 128K, Max], GPU layers [Auto, All, number], thinking
    [Auto, On, Off], temperature/top-p/top-k/min-p sliders with a "Reset" link, system prompt,
    vision toggle when available; Delete for downloaded models), model folders (add path text
    field, **Browse…** on the PC, which opens the folder dialog below and adds what was chosen,
    remove, "Rescan"), and a **Download** tab showing the catalog as clean cards (name,
    one-line description, size, a small fit label: "Runs great on your GPU", "Runs, partly on
    CPU", "Too big for this PC") with a Download button and a slim progress bar from
    `Status.downloads`, plus a field to paste any Hugging Face `user/repo:QUANT`.
  * **Connect iPhone**: QR code on a white rounded tile (scanners need contrast), the code
    `ABCD-EFGH` in large mono with letter-spacing, an expiry countdown and "Generate new code".
    The QR code and the pairing code are shown only while remote access is on (a code is of no use
    to a phone that can't reach the PC); until then a note says to turn remote access on first;
    numbered steps (1. Install Tailscale on the PC and iPhone and sign in with the same account.
    2. Turn on remote access below. 3. Scan this code with the iPhone camera. 4. In Safari tap
    Share → Add to Home Screen). Paired devices list with rename/remove. An **Other apps** group
    (PC only) has "Create an API key": a dialog asks for a name ("API key" by default), makes an
    API-only code and redeems it at once (`POST /api/devices/pair-code` `{"kind":"api"}`, then
    `POST /api/pair`; no cookie is set), then shows the key once with Copy, a warning that it
    won't be shown again, and the base URL(s) (this PC's `/v1`, plus the remote address while
    remote access is on). The dialog doesn't close on a click beside it; the key is never stored.
  * **Remote access**: segmented control (Off / Tailscale (recommended) / Home Wi-Fi only) with
    the RemoteStatus state as a status line, message, URL (copy button) and the actionUrl as a
    button. When something else is already shared on the PC's Tailscale address (the status
    carries `conflict`, see docs/API.md) the card reads "The Tailscale address is already in use"
    with the warning dot and `conflict.summary` (one or two sentences), and the choices follow as
    rows of the same group: a label, one line on what happens, and a small button. "Use this
    address for Oracle" / **Replace** (sends `resolve: "replace"` with the `target` shown) and
    "Give Oracle its own address" / **Keep both** (`resolve: "keep-both"`). One of them is the
    primary button: Keep both while the other program is running, Replace otherwise. A choice the
    PC doesn't offer (`canReplace` false, `keepBothUrl` empty) has no row; a line of small print
    says why keeping both isn't possible. While a choice is carried out (up to 25 s) the pressed
    button shows a spinner and "Working…", both buttons are `aria-disabled`, and a `role="status"`
    line says it can take up to half a minute. A refusal is a toast and the card comes back with
    the focus on the button; success shows the ordinary "On" card with the address (with `:8443`
    after Keep both) and a toast, and the focus moves to the mode switch. The terminal command
    (`conflict.command`) is one line of small print under the card. A paired device sees the same
    title and explanation and the line "You can sort this out on the PC running Oracle, in
    Settings → Remote access.", no buttons and no command (`remoteConflictView` in `ui/access.js`
    decides all of this). The card is redrawn only when the remote status itself changes, and a
    redraw keeps the keyboard focus (`keepFocus`).
    Below it, a group "This PC" with the switch "Keep this PC awake" (`keepAwake`): while
    remote access is on and the PC is plugged in, Windows won't put it to sleep by itself. Any
    device may change it; on a paired device the group reads "Your PC" / "Keep the PC awake".
  * **llama.cpp**: installed version + backend (with the engine's note under the path: why another
    build than planned, or that an automatic update went back), "Update available" badge,
    "Install / Update" with backend choice (Recommended, CUDA, Vulkan, CPU, ...), "Check for
    updates", "Install updates by itself" (PC only), devices list, VC++ runtime warning with
    download link, Restart server, open classic Llama Chat (PC only).
  * **Logs**: server/app log viewer (mono 12 px on `--code-bg`, auto-refresh while open, copy),
    with one tertiary line under it saying what a log can contain (Windows user name, folder
    names, network addresses, device names) before it is posted publicly. First-run setup opens
    the same viewer as a dialog from "Show details" next to an install problem.
  * **About**: mark + version, links to the GitHub repo and docs.
  * **On a paired device** (`/api/auth` `local` is false, or unknown) the controls only the PC may
    use are hidden, each replaced by one muted line ("You can … on the PC running Oracle."): "Start
    with Windows", adding model folders (removing still works), the remote-access switch (status
    and address still show), "Install or update" llama.cpp, pairing codes and API keys, and
    Rename/Remove on other devices (a device may rename or remove itself). The rules live in
    `ui/access.js` (no DOM, unit-tested). The gateway refuses these with 403 anyway.
* **First run** (Status.firstRun): a full-screen, centred, card-less flow over the faint background
  animation with a 4-step progress indicator (small dots/segments): (1) welcome + detected
  hardware, (2) install llama.cpp (one primary button, recommended backend preselected, progress
  bar with plain-English status), (3) pick a model, see "First run, step 3" below, (4) done →
  chat. On a paired device step 2 waits for llama.cpp to be installed
  on the PC instead of offering Install. When llama.cpp is installed but can't start
  (`Status.server.state` is `error`: a missing Visual C++ runtime, the antivirus), step 2 shows the
  reason and its primary button is **Try again** (`POST /api/server/restart`; "Starting…" until the
  status says running or gives the reason again) instead of Continue, because nothing further on
  works without it. Back and the step's primary button sit in a bar that stays at the bottom edge
  of the window when a step is taller than the window; the list fades out above it and never
  shows below it. When `Status.firstRun` turns false because setup was
  finished somewhere else (the PC, another tab), setup closes into the chat with a toast "Oracle is
  set up and ready."; if this page started an install or download itself, its own steps carry on.
* **First run, step 3** ("Choose your first model") always shows two ways under two equal
  headings (`h2.way-title`), in this order, in every state: **Use a model I already have** and
  **Download a new one** (the recommended downloads with fit labels, as before). Nothing else
  on the page looks like a heading, and neither way is ever hidden or folded away.
  * On the PC, with no model known, Oracle looks for models by itself (`POST /api/models/find`):
    one calm line "Looking for models on this PC…" with the small spinner, the download list
    stays usable meanwhile. What it finds is listed as **Found on this PC**: one row for each
    folder (the app or folder name, the full path in mono, "3 models · 148 GB · names") with one
    button, **Use this folder**. Using a folder adds it to the model folders (the same
    `PUT /api/settings` as Settings → Models), Oracle reads it, and its models appear at the top
    of this section as the usual radio rows; the best fit is chosen and Continue works as always.
  * Under the rows: **Choose a folder…** (the folder dialog; "Look in another folder…" once
    something is listed) and **Search again** ("Search this PC" before the first search).
  * Models Oracle knows already are listed first and nothing is searched; the two buttons stay.
  * Nothing found: one sentence saying where Oracle looked ("Oracle looked in your own folders, in
    other AI apps and on your drives and found no models."), then "Choose a folder…", then the
    download list. Models from Ollama are named as something Oracle can't read. A search that ran
    out of time says so; a folder that turned out to hold no usable model says so and changes
    nothing else.
  * Long lists start short (4 models, 3 folders) with "Show all N models" / "Show all N folders".
    When models or folders are listed, the first heading carries a small link "or download a new
    one" that moves the page and the keyboard to the second heading, because that heading can then
    lie below the edge of a small window.
  * The hint next to the disabled Continue says what is missing in each state: "Looking for your
    models. You can also download one.", "Use a folder or download a model to continue.", "Choose
    a folder or download a model to continue.", "Reading the models in that folder…", "Continue
    becomes available when the download finishes (42%)." It is empty once a model is chosen.
  * A paired device can't look at the PC's folders: the first section shows the models the PC
    knows and one line, "To use models that are already on the PC, choose their folder on the PC
    running Oracle." No search, no dialog. The download list works as on the PC.
  * Looking for models or adding a folder counts as this page's own action (setup doesn't close
    under the user while it reads the folder); when the folder brought nothing, that is undone, so
    a setup finished elsewhere still closes this page. Leaving the step cancels a running search.
* **Folder dialog** (`ui/folderpicker.js`, PC only; from step 3 and from "Browse…" in Settings →
  Models): a normal dialog, "Choose a folder". A bar with **Up one folder** (icon button), a mono
  field holding the path of the folder that is open (a path can be typed or pasted; Enter or
  **Open** opens it), then the list of folders (`.menu-item` rows with a folder or drive icon, an
  accent badge "3 models" on folders that hold models, a chevron), one status line, and **Cancel**
  / **Use this folder**. It opens on "Your folders" (Desktop, Documents, Downloads, the user
  folder) and "Drives". The status line says what choosing the open folder gives ("Oracle sees 3
  models in this folder.", "No models in this folder. Model files end in .gguf.") or, in danger
  colour with the alert icon, why a folder can't be shown (protected, drive not connected, not a
  path); the list then stays where it was. "Use this folder" also takes a path that was typed but
  not opened yet (the status line then reads "Press Open to look inside, or use this folder as it
  is."). Files are never listed. Keyboard: the list is one Tab stop; Up/Down/Home/End
  move, a letter jumps to the next folder starting with it, Enter or Right opens, Left, Backspace
  or Alt+Up goes up (the keyboard lands on the folder just left); Esc closes and focus returns to
  the button that opened the dialog. On a phone-sized window rows are 44 px high.
* **Toasts** (bottom centre above the composer, `--surface-raised`, 14 px, icon + text, auto-hide
  4 s), e.g. "Switched to Qwen 3.6 35B". A toast is at most 520 px wide; a longer message (an
  error from the PC) wraps, with the icon on its first line. "Chat deleted" with **Undo** stays
  for 10 s (the delete reaches the PC only then); when the keyboard is in use Undo takes focus,
  and focus returns to the composer afterwards. A download that stops while its card isn't on
  screen gives "<name> wasn't downloaded." with **Show**, which opens Settings → Models →
  Download, where the reason and "Continue download" are.
* **Busy buttons keep the keyboard**: a button that was just pressed and has to wait for the PC
  (Install, Download, Cancel download, Try again) is marked `aria-disabled="true"` and ignores
  clicks; it is never given the `disabled` attribute, which would make the browser drop focus to
  the page. When a redraw replaces it, focus goes to the control in the same place (`keepFocus`
  in `ui/dom.js`, `data-focus-key` when the label changes; `downloadSlot` in `ui/downloads.js`).
  "Save a test report" (Settings → About; it runs for minutes) keeps its run in the module, so
  the page drawn again (another tab and back) still shows the small spinner and "Running the
  checks…" (`aria-busy`), and pressing it again asks for nothing.
* **Messages waiting to be sent** (`ui/queue.js`, rows above the message box while a reply is
  written: `Send now`, Edit, Remove; Edit turns the row into a box with Cancel and Save): a row
  whose call is on its way is `aria-disabled`, and every redraw puts the keyboard back on the same
  control of the same row; after Save or Cancel on the row's Edit; when the row went away (Remove,
  or it went out by itself) on the same control of the next row, else the one before; after
  `Send now`, and when no row is left, in the message box. On a phone the edit box is 16 px and
  every button 44 px to a finger. The PC's answer to the page's own change shows at once; its
  news on the reply's stream can come later (behind the reply's words), so until the stream has
  caught up with that change (4 s at most, `ownQueueWait` / `streamQueueNews` in
  `ui/queuestate.js`) older news is skipped: a row just added never blinks away, and an edit box
  isn't closed by news from before it (2.2.1; the smoke test's queue part runs its first two steps
  with `/__preview/delay?what=queue`).
* **Unsaved model settings** ask "Save your changes?" (Save / Discard / Cancel) on every way out
  of the page: Done, the X, Esc, a click outside, another tab, Ctrl+Shift+O, and the browser's
  Back (the address is put back first, see `holdSettingsRoute` in `app.js`).
* **Connection lost**: a slim banner at the top of the main column ("Reconnecting…" with a small
  spinner) when `/api/events` drops; auto-reconnect with backoff; the logo in the
  sidebar's status row falls to pieces (amber while it tries again, red and crossed out when it can't).
* **The logo in the status row** (3.12; the owner asked for it: turning clockwise, glowing, blinking;
  green only while connected or writing, no other colours): `ui/statusmarkstate.js` decides the state from the status, `ui/statusmark.js` draws
  it. Every state has its own shape, not only its colour, except
  "writing a reply": that is the whole logo, faster and brighter (the owner wanted no dot in it), and with a thicker ring under reduced motion. A model that isn't in memory is still "Connected":
  it loads with the next message. A timer draws 12 pictures a second while Oracle rests and 24 while it
  works, none while the page or sidebar is hidden, and `prefers-reduced-motion` keeps it still. Don't turn
  it into a CSS animation: that runs at the screen's full rate, on the graphics card the model needs.
* **Loading** (first paint before status arrives): the sidebar and composer skeletons in final
  position (subtle `--surface` shimmer), never a blank page or spinner-only screen.

Phone (< 900 px): sidebar becomes a slide-over drawer (hamburger at top-left, swipe from the left
edge to open, dimmed scrim, tap outside to close); top bar shows menu button, title, new-chat
button; composer pinned to the bottom above the keyboard (use `visualViewport` to keep it visible;
`env(safe-area-inset-*)` padding; `viewport-fit=cover`); 16 px inputs and text boxes to avoid iOS
zoom (every one, the queue's edit box and the project dialogs' "What is it about?" too); tap
targets ≥ 44 px (small icon buttons keep their drawn size, or grow a little, and get the area from a
`::before` expander that must not overlap a neighbour's or be cut off by a scroller; the code-block
Copy button is 40 px high, clipped by its block); message actions always
visible; settings as a full-screen sheet; menus as bottom
sheets.

## Behaviour details

* State comes from `GET /api/events` (status) + REST calls. Chat streams use `GET
  /api/chats/{id}/stream` via `fetch` + ReadableStream parsing of SSE (so cookies/Bearer work the
  same) and resume automatically after network hiccups or when the app returns to the foreground
  (`visibilitychange`). A stream that has been silent for 50 s is reconnected (the PC sends at
  least a ping every 20 s). The chat list is read again every 15 s while the page is visible and
  on focus or wake, and the open chat is loaded again when the list has news about it that isn't
  this page's own doing. A settings save that gets 409 loads the settings again and retries once.
* Routing with the URL hash: `#/chat/<id>`, `#/new`, `#/settings/<tab>`; `#pair=CODE` triggers
  pairing. Back button works.
* Pairing screen (when `/api/auth` says not authenticated): faint background animation, centred
  column (max 380 px): mark, "Connect to Oracle" (24 px), one sentence of help, a code input
  (mono, auto-uppercase, accepts with/without dash, formats as ABCD-EFGH), device name prefilled
  ("iPhone" / "Browser"), and a full-width primary Connect button; on success go to chat. The
  hint under the code says where to find one: Settings → Connect iPhone on the PC, or, on the PC
  itself ("Require pairing on this PC too" on), the tray icon's "Connect iPhone…". If the
  URL had `#pair=CODE`, pair automatically and then show a hint "Tip: tap Share → Add to Home
  Screen to use Oracle like an app" on iOS Safari (not standalone). Keep `#pair=CODE` in the URL
  until the first chat loads so that "Add to Home Screen" captures it (the home-screen app has
  separate storage and pairs itself with the same code).
* Markdown (`markdown.js`): escape ALL HTML first, then render: headings, paragraphs, bold,
  italic, strikethrough, inline code (`--surface` fill, radius 6, 0.9em mono), fenced code blocks
  (`--code-bg`, 1 px border, radius 12, a header row with the language label in 12 px mono
  tertiary, a 28 px **Wrap** icon button (`.md-code-wrap`, `aria-pressed`, accent while on; since
  3.0) and a ghost Copy button that briefly shows "Copied"; light keyword highlighting for
  common languages in muted, harmonious colours is optional), block quotes, ordered/unordered/task
  lists (nested), tables (GFM; hairline borders, header row on `--surface`, horizontally
  scrollable), horizontal rules, links (accent, underline on hover; only http/https/mailto;
  `target=_blank rel=noopener noreferrer`), autolinks. Never `innerHTML` raw model text. Math:
  render `$...$`/`$$...$$` as monospace code (no library). Unit-testable as an ES module exporting
  `renderMarkdown(text) -> htmlString`. For a reply that is still being written there is
  `renderMarkdownBlocks(text, { open: true })`: the same rendering block by block, saying which
  blocks can no longer change ("settled"), and drawing what is unfinished at the very end the way
  it will end up ("**bol" is bold, "[link te" is link text, an open code span is code).
* A reply being written (`ui/typewriter.js` for the pace and the cut points, `ui/chat.js` draws):
  the text flows in letter by letter at an even, quick pace instead of in the chunks it arrives
  in. Same for the thinking while its section is open. The rules:
  * Pace: with b letters waiting and the model writing a letters per second (smoothed over
    600 ms), letters are shown at `max(30, a, b / 0.2 s)` per second, worked out per animation
    frame from the time that passed (never a timer per letter). So the screen is about 0.2 s
    behind a fast model, a slow model's tokens are spread out evenly, and a pause is used to
    finish what is left. When the reply has ended, the rest is on screen within 250 ms and only
    then do Copy, Regenerate and the stats line appear. The constants are `PACE` in
    `typewriter.js`; the iPhone app uses the same ones (`Support/Typewriter.swift`).
  * Never cut inside: a character as the reader sees it (emoji, accents, flags), a marker and
    the first letter it applies to, a code fence line, a table row (a table starts with its
    first two lines), the address part of a link, an HTML entity, maths. The reveal waits in
    front of such a unit until it is complete or the reply ends. Raw Markdown must not flash.
  * Shown at once, no typing: what a chat already holds when it is opened or the connection
    comes back (only text that arrives after that is typed), everything after Stop, a stopped or
    replaced reply, a reply more than 2,000 letters ahead (one that arrives in one piece), after
    the tab was hidden or a frame came more than 400 ms late (no replay), and always with
    "Reduce motion".
  * Drawing: blocks that are settled are left alone, only the last ones are patched in place
    (text nodes grow, so a selection survives); no whole-message `innerHTML` per frame. When
    the reply is complete the result must equal `renderMarkdown(text)` exactly (it is checked,
    and replaced if it ever differs). A change to `markdown.js` must keep
    `tests/web/typewriter.test.mjs` green: it compares the two renderings for every prefix.
  * Scrolling follows the reply only while the reader is at the bottom; an upward scroll lets
    go at once. No decoration: the pulsing dot is the only sign of writing, there is no cursor.
* Accessibility: semantic landmarks, focus-visible rings, aria-live polite region for the
  streaming reply's completion (said when the reply is on screen in full; the conversation is
  `aria-busy` while a reply is written, so the letters are not read out one by one), labelled
  icon buttons (aria-label + tooltip), keyboard navigable
  menus (arrow keys, Esc, focus return), contrast ≥ 4.5:1.
* Service worker (`sw.js`): the file names carry no version, so it keeps one version at a time
  and never mixes two in a page. A new version is copied whole into a new cache (`CACHE`, bumped
  with every change to a file it keeps) straight from the PC (`cache: 'reload'`) before it takes
  over; if a file can't be fetched the install fails and the version before stays, with its whole
  copy. The copy is written only then. Opening the app goes to the PC first (3 s), else to the
  copy; every file of that page then comes from the same place: from the PC (`no-cache`, no time
  limit, the copy only when the PC can't be reached) or from the copy. `tests/web/sw.test.mjs`
  plays this through.
* PWA: manifest (`name` "Oracle", `short_name` "Oracle", `display` "standalone", `background_color`
  and `theme_color` `#0d0f0e`, icons 192/512 + maskable) WITHOUT `start_url` (so a Home Screen
  install keeps the current URL incl. `#pair=`), `apple-touch-icon`, `apple-mobile-web-app-title`,
  `apple-mobile-web-app-status-bar-style` `black-translucent`, `theme-color` meta,
  `viewport-fit=cover`.
* CSP-friendly: no inline scripts or inline event handlers (the server sends
  `default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'`).
* Performance: first paint < 300 ms on the PC; no layout shift when the model status changes;
  virtualize nothing (chats are small) but render long chats incrementally.

## Tools (web search): the "+" menu, the work row, Sources

Shown only when `Status.features` lists `"tools"` (an Oracle 1.0 PC keeps the plain "Add images"
button). Exact words: design 1.1 and 1.2 (`ui/toolsmenu.js`, `ui/steps.js` and `settings.js` hold
them as constants).

* **"+" menu** (`ui/toolsmenu.js`): the "+" in the message box (tooltip `Add pictures and tools`)
  opens a menu, a popover on the PC (320 px, above the "+", `top-start`) and the bottom sheet on a
  phone: `Add pictures`, heading `Tools`, one row per tool (`Web search` / `Look things up on the
  internet`) with the switch at the right, `Tool settings` (opens Settings → Tools). The menu is a
  `role="menu"`; a tool row is one `menuitemcheckbox` (the switch inside is drawn from its
  `aria-checked`), arrow keys move, Space or Enter switches, Esc closes and gives the keyboard back
  to "+". A row that can't be used stays focusable with `aria-disabled` and a reason line under it
  (`aria-describedby`); "This model can't use tools." ends with `Choose a model` (opens the model
  picker). The switch belongs to the open chat (`PATCH /api/chats/{id}` `{"tools":{"web":…}}`,
  changed at once and put back with a toast when the PC refuses); on the new-chat screen it is
  kept in `state.draftTools` and sent with `POST /api/chats`; until it is touched the setting
  `webSearchDefault` decides. `POST /api/chats` always carries `tools` when the PC has the feature
  (`{}` when no switch was touched, `newChatTools`): the PC applies `webSearchDefault` only to
  apps that send it (an app from before 2.0, which doesn't show the setting, gets web search off).
  The first time web search is switched on in a browser (localStorage
  `oracle.webNoteSeen`, set when the menu closes) a note in the menu says what leaves the PC; on
  the PC it has the checkbox `Keep it on in new chats` (the setting `webSearchDefault`), on another
  device it adds `The PC does the searching.` Other tools add their rows with `addToolRow(fn)`.
* **Pill**: a tool that is on shows left of the model button: `Web search` with an x (28 px high,
  `--accent-subtle`, 13 px `--accent`) on windows ≥ 900 px, a 32 px round globe below that
  (spoken `Web search is on. Turn off`, 44 px tap area). Turning it off is the same as the switch.
  The line under the box on the new-chat screen reads `Runs on your PC. Web search is on: search
  words go to the internet.` with a globe while it is on.
* **Work row** (`ui/chat.js` with `ui/steps.js`): a reply with steps has one row in place of
  Thinking, with the icon of the current (else the first) step's kind. While the reply is written
  it shows one live label with the shimmer: `Thinking…`, `Searching the web…`, `Reading
  example.org…`; once answer text follows the last step it is quiet. Finished, it is the PC's
  `stepsSummary` (phrases joined with ` · `; `Web search didn't work` in `--warning`); a phrase is
  never split: a long summary wraps after a ` ·` on the PC, and on a phone the row stays one line
  ending in an ellipsis, the chevron beside it. Opened, it
  is one timeline: thinking passages and step lines in the order they happened (`Step.at` cuts the
  thinking), then, once the reply is finished, every source with its number. A step line: 16 px
  icon, title 14 px `--text`, detail 13 px `--text-secondary` with an ellipsis, result 12 px mono
  `--text-tertiary` at the right, error 13 px `--warning` under it; 32 px high (44 px on touch).
  Each change of a step is said once through the polite announcer (title, or title and error),
  never letter by letter.
* **Tools and the typewriter**: a `step` event records a gate (`typewriter.gateAt`: how much text
  and thinking had arrived); the step is shown only when the reveal has put that much on screen
  (`gateOpen`), then at once (never typed). Steps from a snapshot, a reload or a finished reply
  have no gate. The Sources row, the notices and `Search the web for this` appear with Copy and
  Retry, after the reveal has ended. `renderMarkdown` stays a pure function of the text: citation
  links and the live link rule are a pass over the drawn blocks (`steps.decorate`), so the rule
  "what is streamed equals `renderMarkdown(text)` for every prefix" still holds.
* **Sources** under the answer: label `Sources` (12 px, 500, tertiary), then chips (28 px,
  radius 8, 1 px `--border`, `--surface`; number 12 px mono tertiary, name 13 px secondary, at
  most 180 px). A chip is shown for a source that was read or is cited, else for the first three;
  the rest sit behind `+n results` (no border), which opens the work row at the list of all
  sources. Desktop: at most two rows, chips that would start a third fold into `+n`; phone: one
  row that scrolls sideways. A web chip opens the page in a new tab (only http/https, after
  `safeUrl`); a file chip calls the opener set with `setFileSourceOpener` (projects).
* **Citations**: a `[2]` in the answer text becomes a 12 px mono accent link to source 2 when this
  reply has a source 2 (`Source 2: example.org`); other numbers, and anything in code, stay text.
* **Links while a reply streams in a chat with outside text** (a tool was used, or the chat is in
  a project): a link whose address (path and query included, compared as
  `prompt.canonical_address` does) is neither a source of the chat nor typed by the user is shown
  as `label (address)`, the address as code, the same as the PC stores it when the reply ends.
* **Notices**: quiet lines under the reply, 13 px `--text-secondary`, 8 px above, 4 px apart, no
  icon and no alert role.
* **`Search the web for this`**: under the newest reply of a chat with web search on when that
  reply used no tool, a ghost button (13 px, 16 px globe) next to Copy and Retry; it regenerates
  with `{"force":"web_search"}`.
* **Model picker**: rows of models Oracle has seen loaded say `Tools` or `No tools` in the meta
  line.
* **Settings → Tools** (tab shown with the feature): the privacy paragraph, the switches `Web
  search` and `On in new chats`, `Search the whole web with Parallel, Exa and Tavily`, the field `Your own SearXNG address (optional)` (saved on Enter or
  when it loses focus; red when the PC refuses it), and `Search services`: one line per service in
  the order they are tried (`GET /api/web/status`) with `Test search` (`POST /api/web/test`) and
  the offline sentence. On another device the switches are their state in words with "You can
  change these on the PC running Oracle." and there is no `Test search`.
* **Outside strings are text**: step titles, details, results and errors, source titles and site
  names, notices are put into text nodes only (`steps.js` builds its elements with
  `createElement`/`textContent`); only the reply text goes through the Markdown renderer. The
  smoke test sends `<img src=x onerror=…>` through all of them and checks nothing was made.

## Context size: the button before Council and Thinking (2.4)

Shown only when `Status.features` lists `"context"` and there is a current model. Contract:
docs/API.md, "Context size". Words and pure helpers in `ui/context.js` (no DOM,
`tests/web/context.test.mjs`); the button and its menu in `ui/contextpicker.js`, styled with the
Thinking button's classes (`.effort-btn`, `.effort-menu`).

* **Button**: the `context` icon (two brackets around two lines) and the size: the real size
  while the model is loaded (`16K`), else the choice (`Auto`, `32K`; Max shows the model's
  maximum). A choice other than Auto has an accent icon. Tip `Context: Auto (16K now)`. Its
  own classes (`.context-btn`, `.context-menu`, `.context-row`, `.context-note`) share the
  Thinking rules, so `.effort-*` selectors find only Thinking. Below 480 px there is no room next
  to Send: the button is hidden and the "+" menu has a `Context size` row (help: the choice)
  that opens the same menu as a bottom sheet.
* **Menu**: heading `Context size · <model>`, then Auto, the fixed sizes below the model's
  maximum (8K to 256K; a size chosen in Settings that isn't one of them is listed too), and
  `Max (128K)`, each with a short help line; the footnote says it is for the model in every chat
  and reloads it. Choosing a row toasts `Reloading <model> with a context size of 32K…` (or the
  PC's notice), then `<model> is ready with a context size of 32K.` or, if loading fails, that a
  smaller size is needed.

## Thinking: the level button next to the model button

Shown only when `Status.features` lists `"effort"` (an older PC keeps its own setting and the
message box has no button). Contract: docs/API.md, "Thinking". Words and pure helpers in
`ui/effort.js` (no DOM, `tests/web/effort.test.mjs`); the button and the menu in
`ui/effortpicker.js`.

* **Button**: right before the model button, ghost, 32 px high, the 16 px thinking icon and the
  level's word (13 px, 500): `Auto`, `Off`, `Low`, `Medium`, `High`. A level other than Auto is
  drawn in `--text` with an accent icon. Spoken `Thinking: Medium. Change`; tooltip `Thinking:
  Medium`. The tap area grows to 44 px on a phone. On the narrowest phones (< 360 px) it is the
  icon alone (accent when a level is set; the word stays in its name), so the model name keeps
  some room.
* **Menu**: a popover above the button on the PC (288 px, `top-end`, heading `Thinking`) and the
  bottom sheet on a phone (title `Thinking`). One `menuitemradio` row per level the model offers
  (`modelLevels`: `Status.model.effort`; every level when not known): the word and a help line
  (`The model's own setting`, `Answer straight away`, `Think briefly`, `Think a normal amount`,
  `Think hard`), a check at the chosen one; 44 px rows, 52 px in the sheet. A footnote: `For this
  chat. More thinking can help with harder questions, but takes longer.` The menu opens at the
  chosen level; arrows move, Enter picks, Esc closes and gives the keyboard back to the button.
* **A model that can't think** (`Status.model.thinking: false`): the button is a greyed 32 px
  icon with `aria-disabled` (still focusable) and the tooltip `This model can't think before it
  answers.`; its menu has no levels, only that sentence and `Choose a model` (opens the model
  picker). The chat keeps its level for the next model.
* **Whose level**: the open chat's (`Chat.effort`; `PATCH /api/chats/{id}` `{"effort":…}`, changed
  at once and put back with a toast when the PC refuses). On the new-chat screen it waits in
  `state.draftEffort` and goes with the first send; opening a new chat starts at Auto. Every send
  and regenerate carries the level the button shows (`effortBody`). A level the model doesn't
  offer is shown as the next one up (`shownLevel`), as the PC uses it.
* **Used all its room for thinking**: the PC's sentence in the reply's notice, then the buttons
  `Retry with Medium thinking` (or `Retry without thinking`; from `Message.retryEffort`, which
  regenerates at that level and makes it the chat's) and a ghost `Retry`, on their own line under
  the sentence.

## Screen control: the switch, the cover, the banner, the screenshots

Shown only when `Status.features` lists `"screen"` (an older PC shows none of it). Contract:
docs/API.md, "Screen control"; words: design 1.4 and 1.5. What the page knows is in
`ui/screenstate.js` (no DOM, `tests/web/screenstate.test.mjs`); `ui/screenbar.js` draws it.

* **The app window**: Oracle opens its window with `?w=app` in the address; the page keeps that
  mark in `sessionStorage` for the window's life. In an ordinary browser tab on the PC the switch
  says `Screen control works from the Oracle app window. Open it from the tray icon.`
* **"+" menu row** (the PC only; other devices never see it): `Screen control` · `Let the model use
  the mouse and keyboard`, a `menuitemcheckbox` with a switch like web search's. Greyed with the
  reason under it, in the PC's own order (`screenReason`): `Off. Turn it on in Settings → Tools.`,
  `Check this PC first: Settings → Tools.`, the app window, `Screen control needs a model that can
  see pictures.` / `This model can't use tools.` / `This model points too poorly for screen
  control.` (each with `Choose a model`), `Test this model first: Settings → Tools.`, the context
  size, `This chat has web pages in it. Start a new chat for screen control.`, or the PC's own
  `available` sentence. A chat switched off from another device shows `Switched off: this chat was
  changed from …` (`Chat.tools.screenWhy`). Switched on, web search is greyed (`Off while screen
  control is on`) and the pill `Screen control` (a round monitor icon on a phone) turns it off.
  Whether a chat is on comes from `Status.screen.armed`, so the 30 minutes and a restart show at
  once. On the new-chat screen it waits in `state.draftTools.screen`.
* **Where `Status.features` lists `"screenAnywhere"`** (Oracle 3.12) no chat has the switch: the row is a line of
  text (`toolInfo`) on every device, `Just ask, in any chat: “open Notepad and …”` or the reason it can't be
  used (without the app window and the web pages, which don't matter any more). The rows of other machines'
  screens are the same. In Settings `Stop after` is gone and the note is `HONEST_ANYWHERE`.
* **During a run, on the PC's own page**: a cover over the whole page (`--bg`, the mark,
  `Oracle is controlling the PC.`, a secondary `Stop`), the page behind it inert and the window
  title `Oracle`. Nothing on the page can be used, so a model that clicks into it can't change
  anything; the bar at the bottom of the screen is where the person answers.
* **During a run, on another device**: a 44 px banner under the top bar (warning-coloured monitor
  icon, `Oracle is controlling the PC.`, `Stop`), Send waits with the line `Oracle is controlling
  the PC. You can send again when it has finished.` A waiting screen step says `Waiting for your
  answer on the bar at the bottom of the screen.`, or has the buttons itself when it names its question
  (`askId`: the person wrote from here, not from the PC); typed text arrives only as a count.
* **Screenshots** (the PC only): a 96 x 54 thumbnail at the end of each screen step's line, opening
  the picture viewer; a picture that is gone (its days are up) removes its thumbnail. Other devices
  get no screenshots at all.
* **A stopped run** ends with its notice (`Screen control stopped: you pressed Stop.`) in place of
  the plain `Stopped`.
* **Settings → Tools → Screen control (experimental)** (the PC; elsewhere `You can change this on
  the PC running Oracle.`): `Check this PC` with its result line (13 px `--text-secondary`, with a
  6 px accent dot in front when it passed, `--warning` when not; never green text), the `Screen
  control` switch (greyed with `Check this PC first.` until the check passed; the PC then asks its own Windows
  question), `Test this model` with its result, `Stop after` (actions and minutes), `Keep
  screenshots` with `Delete screenshots now`, and the note (what screen control is good for, said
  honestly, which already says that Oracle asks before every action, so the design's separate line
  for it is left out; `About 14 seconds per step with <model>.` once the
  loaded model was tested).

## Projects: the list, a project, files and the upload queue

Shown only when `Status.features` lists `"projects"`. On an older PC there is no Projects row and
`#/projects` or `#/project/<id>` falls back to `#/new` (history replaced). Exact words: design 1.3
and 1.5; `ui/projectops.js` holds them in `T` with the pure helpers (no DOM, unit-tested in
`tests/web/projects.test.mjs`); `ui/projects.js` builds the pages and dialogs.

* **Routes and views**: `#/projects` (the list) and `#/project/<id>`. Only one main view is in the
  DOM: `app.js` swaps the chat column and the projects view (`showView`), so there is never a
  second `.composer-input`. The window title is `Projects – Oracle` or `<name> – Oracle`.
* **Sidebar**: a `Projects` row under `New chat` (current on the Projects pages); a `Projects`
  section with the starred projects (at most five; menu Star/Unstar, Rename, Delete) and `All
  projects`, hidden while searching; a chat in a project carries the project's name as a quiet
  suffix (13 px tertiary, at most 40 % of the row, shrinks first). The chat row menu and the chat's
  title menu gain `Move to project…`. The top bar of such a chat shows the crumb
  `<project> / <chat title>`; the project is a link to its page.
* **List page** (max 1040 px wide): title, `New project`, search (name or description, any case;
  `No projects match "…".`), a grid of cards (name, description in two lines at most, a mono line
  `3 files · 2 chats · 3 days ago`, a star). Loading: six skeleton cards. None: the sentence
  `T.empty` and `New project`. A failed refresh keeps the list with `This may be out of date.`
  and `Try again`.
* **Project page**: `Projects` back link, the name (a button: renames in place, Enter saves, Esc
  cancels), star, `Project options` (Star, Edit details, Delete). Then a message box with the
  placeholder `Start a chat in this project` (the first message creates the chat with `projectId`
  and moves to `#/chat/<id>`), and the project's chats (title, a plain preview of the last reply
  without Markdown or `[n]`, the time). At the right (320 px column, 32 px gap; under 1100 px
  below the message box in two columns) the `Instructions` card (four lines of preview, `Edit`;
  `Add instructions` with the help line when empty) and the `Files` card.
* **Files card**: `Add files` (a file picker, any type but pictures), the capacity line with a
  4 px bar (`Read in full with every message · 6 % of <model>'s context size`; the two
  `Too much to read at once…` lines in `--warning`; `Load a model to see how much of this it can
  read.` without a bar), upload rows, then one 44 px row per file: kind icon, name, a line
  (`PDF · 471 KB`, `Reading…`, or the PC's note in `--warning` when no text was found), `added
  from <device>` when another device added it. The `…` menu (shown on hover or focus on the PC,
  always on touch): `View text` (a dialog with one `<pre>`, `This is the text the model reads.`;
  a file chip of a reply opens it at the quoted passage), `Download`, `Remove`. While a file is
  being read or uploaded the page reloads the project every second.
* **Phone** (< 900 px): the side cards become two rows (`Instructions` with its first line,
  `Files · 3` with the capacity line); each opens a full-screen sheet. View text and the
  instructions dialog are full screen too. Every button is at least 44 px to tap.
* **Upload queue** (`queueUploads` in `projectops.js`): files go one at a time for the whole page,
  in the order they were chosen or dropped. Each is read with `FileReader`, sent as JSON with
  base64 by `XMLHttpRequest` (the only request not made with `fetch`, for
  `upload.onprogress`), and shown as a row: `Waiting…`, `Uploading… 40 %` with a bar, then the
  file row once the PC lists it. Refused before sending: empty files and files over 20 MB. A
  refusal from the PC (a picture, the same file twice, a full project) keeps the row with the
  PC's sentence and an x. Status 0 or 408 shows `Upload interrupted.` with `Try again`. A 409
  `Another file is being uploaded…` (another device) is retried after 1.5 s, at most 30 times.
* **Dropping**: anywhere on a project page shows a dashed overlay (`Drop files to add them`). A
  file that is not a picture dropped or pasted on a chat opens `Files go into projects` /
  `Create a project with this file?` (`Cancel`, `Create project`): a project named after the
  file is made, the file is queued and its page opens. Pictures still go into the message.
* **Dialogs**: `New project` (name, `What is it about? (optional)`, `Only for you. The model
  doesn't read this.`), `Edit details`, `Instructions` (a warning in `--warning` once the text is
  about 10 % or more of the loaded model's context size: `These instructions use 2,000 of this
  model's context size of 16,384 tokens.`), `Move to project` (search, the projects with the
  current one ticked, `New project…` which creates and moves at once, `No project`).
* **Delete**: `Delete "<name>"?` with `Its instructions and n files will be deleted.` and a box
  `Also delete the chat in this project` (`…the 3 chats…`). The project (and those chats) leave
  the screen at once and a toast `Project deleted` offers `Undo` for 10 s; only then is `DELETE
  /api/projects/<id>?chats=keep|delete` sent (on `pagehide` it is sent at once with
  `keepalive`). A refusal puts everything back with a toast.
* **States**: a project that is gone shows `That project doesn't exist any more.` and `Back to
  Projects`; when the PC can't be reached the page keeps what it shows, greyed, with `This may
  be out of date.` and `Try again` (and the reconnect banner while the connection is down).
* **Outside strings are text**: project names, descriptions, instructions, file names, notes and
  file text are put into text nodes only (no Markdown). The smoke test creates a project with
  `<img src=x onerror=…>` in all of them (`/__preview/hostile-project`).
* **Preview**: `tools/ui_preview.py` has four projects (House renovation: read in full; Tax
  return 2026: too much to read; Garden plans; Book club) and answers the real messages of
  `oracle.projects` in the PC's order. `/__preview/delay?what=upload&seconds=3` slows uploads,
  `/__preview/features?list=tools` hides projects, `/__preview/hostile-project` adds the hostile
  one. Smoke step 8 (`ORACLE_SMOKE_ONLY=projects`) runs every state on the PC and on a paired
  phone; `ORACLE_PROJECTS_DESKTOP` / `ORACLE_PROJECTS_PHONE` (e.g. `1280x800`) set the sizes.

## Oracle 2.1: the animation, artifacts, the project chat and threads, memory

Each part is shown only when `Status.features` lists it (`"artifacts"`, `"memory"`,
`"threads"`); on an older PC nothing of it appears. As everywhere, words and decisions live in a
pure module (no DOM, unit-tested with `node --test tests/web/*.test.mjs`) and a second module
builds the DOM. Every module is in `sw.js`'s `SHELL`.

* **Background animation** (`rain.js`): the falling glyphs run in the main app too, around the
  chat column and on the new-chat screen, never behind text, and stop under
  `prefers-reduced-motion`. `.main[data-rain]` is `quiet` or `full`; Settings → Appearance (General
  before 3.0) → Background animation: Off / Quiet / Full (`digitalRain`, `rainStrength`). This relaxes the
  earlier "setup screens only" rule on the owner's request; text contrast is unchanged.
* **Artifacts** (`ui/artifactparse.js`, `ui/artifacts.js`): a reply's `Artifact: <title>` + code
  block is drawn as a card (`.md-artifact .art-card`), also while it is still being written.
  The panel (`.art-panel`) opens beside the chat (a full sheet on a phone): Preview / Code,
  the version stepper, Edit (saves a version), Copy, Download, Rename, Delete. The preview is
  an `<iframe sandbox>` on `/api/artifacts/{id}/versions/{n}/view`; Markdown is drawn by the
  app itself. `artifactPanel().openKept(summary)` opens one from a project's library.
* **Project page** (`ui/threadstate.js`, `ui/threads.js`, additions in `ui/projects.js`): above
  the message box a choice `Project chat | New chat` (project chat first; placeholder `What
  should this project work on?`). Below: the project chat's row, **Threads** grouped as `Needs
  you` (waiting, ready to look at, failed), `At work`, `Finished`, each a card with a state
  pill, the progress of its checklist, its question with answer buttons, and a menu (Stop, Run
  again, Mark as done, Delete: asked once). `New thread` opens a dialog (task, optional name).
  The side column gains **Project memory** and **Library**; on a phone they are rows that open
  sheets. A starred project's sidebar row shows a dot while a thread needs the person.
* **In a thread or the project chat** (`ui/chat.js`): a bar under the top bar (`.thread-bar`)
  with the state, the checklist (open while it works) and the actions; messages Oracle sent
  itself (`Message.via` starts with `oracle`) are notes (`.msg-note`), not bubbles; the message
  box says `Write to this thread` or `Type your answer`. These chats are not in the chat list
  (`plainChats`), cannot be moved to another project, and the project chat is not renamed.
  A project's ordinary chats are left out of the sidebar too while nothing is searched (`inSidebar`),
  except a starred one and one that waits for an answer; the phones do the same.
  The page follows `Status.threads.version`.
* **Memory** (`ui/memorystate.js`, `ui/memory.js`): `openMemory({scope})` is one window for
  Oracle's memory and for a project's: the notes on the left, the open note's editor on the
  right (one pane at a time on a phone), `Learned lately` with the chat each line came from,
  `Save a copy`, `Clear all`. Settings → Memory has the switches `Remember across chats` and
  `Learn from chats`, a summary and `View and edit`. Settings → Tools has the `Artifacts`
  switch (not on General: that page must fit its window without scrolling).
* **Smoke test**: part `v21` (`ORACLE_SMOKE_ONLY=v21`) walks through all of it on a desktop and
  a phone; `tools/ui_preview.py` plays a project chat that starts two threads, threads that
  tick a checklist, save to memory, write an artifact and finish, one that asks a question,
  and one that fails.

## Oracle 2.2: voice typing

Shown only when `Status.features` lists `"voice"` and `Status.voice` is enabled and not
`unavailable`. Words and decisions are in the pure `ui/voicestate.js` (unit-tested: what a press
does, the 48/44.1 kHz → 16 kHz resampler, base64 of 16-bit samples, putting the words between the
text before and after the cursor); `ui/dictation.js` records (an AudioWorklet, `ui/micworklet.js`,
with a ScriptProcessor fallback) and talks to `/api/dictation`; `ui/composer.js` draws it.

* **The microphone** (`.mic-btn`, 32 px circle, ghost like the "+") sits left of the queue and
  Send buttons. While the one-time download runs, a 2 px accent ring around it shows the progress
  (`.mic-ring`), and a press says how far it got. The first press asks once (`Set up voice
  typing?` with the size) before anything is downloaded.
* **While talking** (`.composer.is-dictating`): the button row is replaced by `.dictation-bar`:
  ✕ (`Esc`), then a pill with a pulsing accent dot, 32 thin accent bars that follow the voice
  (`transform: scaleY`, nothing moves under reduced motion but the bars' height), the label
  (`Starting…`, `Loading the voice model…`, `Listening…`, `Writing it down…`) and a `0:00`
  clock in tabular figures, then ✓ (`Enter`, keep the text) and the Send arrow (keep and send).
  The message box is read-only meanwhile and grows with the words; the text keeps the accent
  caret colour of the box. Every button keeps its 44 px hit area on a phone.
* **Problems** are toasts in plain words: no secure address (`http://` from another device), no
  microphone, permission refused (where to allow it), the PC lost. What was heard so far is kept.
* **Settings → Voice** (`voicePage`): a status card (Ready / Getting ready with Cancel / One-time
  download with Download / Not available), the switch `Microphone in the message box`, Quality
  (segmented: Automatic, Fast, Balanced, Best, with a line on what Automatic picked here),
  Language (select: Automatic + 30 languages), and on the PC only `Runs on` (Automatic, Graphics
  card, Processor) and Remove.
* **Smoke test**: part `voice` uses Chromium's fake microphone (a steady beep that
  `tools/ui_preview.py` "hears" as a fixed sentence, three words per loud second): the setup
  question and the download ring, live words, ✓, ✕, the arrow, Esc / Enter and Settings → Voice,
  on a desktop and a paired phone.

## Oracle 2.2: voice conversations

Shown only with `"talk"` in `Status.features` and `Status.speech` enabled and not `unavailable`.
Rules and words are in the pure `ui/talkstate.js` (unit-tested: what the button does, what is
missing, sentences while a reply streams, code never read, `TurnDetector`, the voice for a
reply's script); `ui/speaker.js` plays sentences (fetching the next while one plays);
`ui/talk.js` runs the conversation and draws its panel.

* **The button** (`.talk-start`, a 32 px accent circle with a sound wave) takes Send's place while
  the message box is empty and nothing is being written. The first press asks once (`Set up voice
  conversations?`, with what is missing and its size).
* **On a project's page** (2.2.1) the box has the button too; the conversation goes where a typed
  message would. **Project chat**: the chat column opens the project chat (found, or made the
  first time) and the conversation starts there. **New chat**: the new-chat screen, its top bar
  `Project / New chat`, with the switches and Thinking level chosen on the page; the chat is made
  in the project when the person first speaks (or sends), so ending before that leaves no empty
  chat. The press only wakes the sound (`readyTalk`: phones allow sound only after a press); the
  conversation starts when the chat column shows. Leaving for Projects ends any conversation,
  microphone included, also one on the new-chat screen before a word was said.
* **The panel** (`.talk`) takes the message box's place: the microphone switch (danger tint when
  paused), the circle (`.talk-orb`: a ring while listening; filled and growing with the voice while
  the person talks or Oracle speaks; breathing while Oracle writes; grey while paused), the title
  (`Listening`, `Listening…`, `Writing it down…`, `Thinking…`, `Speaking`, `Paused`) with a
  two-line hint or the words being heard, and ✕ (`Esc`). Hold to talk: hold the circle or Space.
  The screen is kept awake (Wake Lock) while it runs.
* **Read aloud**: a speaker button in each reply's actions; while it reads, a stop square.
* **Settings → Voice** gets the groups `Voice conversations` (status card with the download, the
  switch, `Taking turns`: Hands-free / Hold to talk, `Interrupt by talking`) and `Oracle's voice`
  (the voices, each with a sample to hear, and `Speed`: Slow, Unhurried, Natural, Brisk).
* **Smoke test**: part `talk` plays a whole conversation with the fake microphone and
  `tools/ui_preview.py`'s fake voice: the setup question, turns, the spoken reply, interrupting,
  pausing, a project's page (project chat; a new chat made only once something is said; the
  microphone let go on leaving), Hold to talk, Read aloud and Settings → Voice, on a desktop and a
  phone.

## Oracle 2.2: message actions and a steady page

Shown with `"messages"` in `Status.features` (an older PC keeps Copy and Retry of the last reply).
Rules and words are in the pure `ui/msgstate.js` (unit-tested: which actions a message offers,
versions, the reaction body, what a delete takes away).

* **Under a message of the person's** (on hover; always on a touch screen): versions `‹ 2 / 3 ›`,
  Copy, Edit (pencil) and Delete (trash). Edit turns the bubble into `.msg-edit`: a growing box
  with the hint `Sending it again keeps the earlier version…`, Cancel (`Esc`) and Send (`Enter`).
* **Under a reply**: versions, Copy, Read aloud, 👍, 👎, Retry (any reply; the tip of an older one
  says what is kept), Delete, `Search the web for this` and the stats. A thumb that is on is
  accent-coloured; pressing it again takes it back.
* **Feedback** (`.feedback`, a popover on a desktop, a sheet on a phone): 👍 is saved at once and
  offers a note; 👎 asks first, with reason chips (`.fb-chip`), a note and `Oracle learns from
  this. It stays on your PC.`; Skip saves a plain 👎. A toast thanks the person after a 👎 or a
  note.
* **Delete** asks first, in words that say what goes (`Your message and Oracle's reply to it…`).
* **In a project chat or a thread** only Copy, Read aloud and the thumbs are offered.
* **A steady page**: when a turn starts (send, Retry, an edit, a queued message, a conversation
  turn), the person's message is scrolled to the top and `.end-space` (blank space after the
  thread) keeps it there while the reply is shorter than the screen. The page never follows the
  reply's end; the round `.jump-btn` appears when the end is out of view and goes there once.
  A turn started on another device moves the page only for a reader who was at the end.
* **Smoke tests**: part `actions` (copy, edit with versions, retry of an older reply, thumbs with
  reasons, delete, a thread's limits) and part `reveal` (the message stays put while a long reply
  is written; the jump button).

## Oracle 2.3: the Council

Shown only when `Status.features` lists `"council"` and the setting `council` (the Council
button) isn't off. Contract: docs/API.md, "The council". Words, rules and the calls to the PC in
`ui/council.js` (no DOM, `tests/web/council.test.mjs`); the button and its menu in
`ui/councilpicker.js`, the council of a reply in `ui/councilpanel.js`, Settings → Council in
`ui/councilsettings.js`. The iPhone app has the same words and rules in `App/Council.swift`.

* **Button**: right before the Thinking button, ghost, 32 px high, the 16 px `council` icon (three
  people); with a style on, the style's word beside it (`Triumvirate`) and the `is-set` look
  (accent icon). Spoken `Council: Triumvirate. Change`, or `Council: Off. Let several models
  answer together`; tooltip the same. On a phone the icon alone, its tap area 44 px at every
  width (`::before` insets, see the composer rules in `app.css`).
* **Menu**: a popover above the button on the PC, the bottom sheet on a phone (title `Council`).
  One `menuitemradio` row per style with a one-line help (`Every seat answers; the chair
  combines`, `Contract, build, review, fix, optimize`, `Three judges vote on the reply`…), a check
  at the chosen one; under them who sits in the chosen style's seats (`3 seats: Analyst, Creative
  and Skeptic.`), the footnote `For this chat. A council takes longer than one model: each seat
  writes first.` and the link `Seats and models` (Settings → Council at the chosen style). While
  another machine's chats are shown (`Status.sync`, "linked"), that machine answers with its own
  seats: the menu and Settings → Council say so (`T.elsewhere`) in place of the seats kept here. The
  whole menu fits on the new-chat screen without scrolling; no help line is cut off.
* **Whose style**: the open chat's (`PATCH` `{"council":…}`, changed at once and put back with a
  toast when the PC refuses). On the new-chat screen it waits in `state.draftCouncil` (until then
  `councilDefault`) and goes with the first send. Send, regenerate and a queued message carry the
  style the button shows (`councilBody`).
* **The council of a reply** (`.council`, above the work row): a toggle row with the `council`
  icon, the label and the style as a badge (left out when the label names it). While the seats
  work the label is the turn being written (`Melchior is voting…`, shimmering, `.is-live`);
  afterwards the PC's phrase (`Council of 3`, `Chose Skeptic`, `Magi: approved, 2 of 3`,
  `Triumvirate: approved after 1 fix round, optimized`). The council's steps and its part of the
  summary are left out of the work row. Opened (kept open per message while the page lives):
  * the Magi: three tiles (`.magi-tile`: name, role and model, `Approve` / `Deny` with an icon,
    the stakes the judge named; `is-approve` accent, `is-deny` danger), then the result and what
    it needed (`Denied, 1 of 3 approved · Critical stakes: all 3 must approve.`);
  * the Triumvirate: the outcome when the row doesn't say it, the tier badge with its words
    (`Tier 1 · Changes you can undo`), `Open issues`, `Questions for you`, and an info line when
    roles shared a model;
  * every turn (`ol.council-turns`): a status dot (pulsing while written, an outline while
    waiting or sat out, warning colour when it didn't work), the title (the PC's step title, else
    `Seat: Work`), the model, tokens and time, and why it didn't work. A turn opens to what the
    seat wrote, through `markdown.js` after `turnMarkdown` (a form's headings in bold sentence
    case, `[MAJOR]` as `Major:`), with Copy (the text as written). The turn being written opens by
    itself while the row is open, unless closed by hand. The PC never checks a seat's links, so
    they follow the live link rule (`decorate` with the chat's allowed addresses): a link to an
    address the chat doesn't hold reads `label (address)` with the address as code;
  * a foot line: `Final answer by Gemma 4 12B, the council took 7 s.`
  `councilText` events add text in place (code points, as the PC counts); a `council` event
  replaces the record. Nothing redraws unless its own signature changed.
* **Settings → Council** (`#/settings/council/<style>`): the Council button switch, `New chats
  start with`, then one style at a time (a segmented control on the PC, a dropdown on a phone):
  its seats as cards (name, role with its help line, a model dropdown with `The chat's model`
  first and only the models llama.cpp can use, a gone model flagged, own words for a custom
  role, with the warning `Tell this seat how to work…` shown as it is typed and `aria-invalid`
  on the box), `Add a seat` and Remove in Merge, Review, Debate and Route (1 to 8 seats; the
  next role nobody has), the three fixed roles of the Triumvirate and the Magi, the chair's model,
  the style's options (Debate rounds; Triumvirate fix rounds and change reviews, with a warning
  when two roles share a model; Magi's `Amend once when denied`), then how the seats run
  (answer length, `Run seats at the same time`, models loaded at once, with a line about the
  PC's memory). Every change is saved at once (typed text after 0.7 s); the PC's 400 sentence
  shows when it can't keep one and the page goes back to what the PC has.
* **Smoke test**: part `council` (`ORACLE_SMOKE_ONLY=council`) on a desktop and a phone: the button
  and menu (keyboard and tap sizes), the Triumvirate live and finished, a turn opened, the Magi
  outvoted and stopped, Off, a Retry with a council (each version shows its own council), a seat's
  links, Settings → Council (seats added and removed, models, custom words, the Triumvirate's
  roles), the style of new chats and the button switched off, and an older PC without the button.
  `tools/ui_preview.py` runs the real `oracle/council.py` with scripted seats; words in the message
  steer it (`strict`/`lenient`, `deny`, `critical`, `council fail`, `slow council`, `with links`).

## Oracle 2.6: Oracle's own tools

Shown only when `Status.features` has `"ownTools"` (`ownSupported` in `ui/ownstate.js`, the
pure part of all of this, tested in `tests/web/ownstate.test.mjs`).

**Settings → Tools → In every chat.** Four switches: **Date and time**, **Search earlier
chats**, **Reminders**, **Run programs and commands**. The last is off until switched on. On other
devices it shows On or Off as text and the group's note is the muted PC-only line (`pcOnlyNote`:
"You can change “Run programs and commands” on the PC running Oracle."), like every PC-only setting.
Switching it on opens a confirm dialog first ("Let models run programs and commands on this PC?" with one
plain paragraph on what a program can do; the button says **Switch on**). Words that are also
read on a phone say "the PC", not "this PC". Under the switches, the programs a model left running,
each with **Stop** (3.7, `ui/programs.js`; hidden while there are none), then the reminders: the ones that
wait (when, message, a delete button named after its reminder: "Delete the reminder “…”"),
then **Shown in the last week**; a line under an empty list gives an example of how to ask.
`ui/reminders.js` draws both lists (inside `keepFocus`, so the keyboard keeps its place after a
delete) and loads them again whenever `Status.reminders` changes (`remindersMark`: the version
and the unseen count together, because the PC's version starts again at 1 with every start).

**A program that wants to run** (`stepLine` in `ui/steps.js`, step kind `code`, the terminal
icon). While the step waits, the work row opens by itself and shows the question, the whole
program in a code box (monospace, long lines wrap, scrolls down inside 320 px: nothing of a
program may sit off to the side, because the person allows exactly what they see), a caution
line in quiet text, and two buttons: **Run it** (primary) and **Don’t run** (36 px high with a
44 px touch area on touch screens, as are the folder answers). The answer carries the step's
`askId`. There is no "Allow all". (Whether a run is asked about at all: **Permissions**, `ui/approvals.js`.) Afterwards the step keeps three folded boxes: **The program**, **What it printed**, **The
error** (each only when there is something in it). Other new kinds have their icon only:
`chats` (speech bubble), `memory` (bookmark), `reminder` (clock).

**A reminder that is due** (`ui/reminders.js`). A notice that stays until it is closed
(`toast(..., {sticky: true, key})`): "Reminder: <message>", with **Open chat** (when its chat
still exists) and **Got it**. A sticky toast is never pushed out by newer toasts (its buttons
are the only way it goes), `key` keeps two reminders with the same words apart, and at most
three reminders show at a time (`MAX_NOTICES`); the next follow as these are closed. The text
is cut after six lines (four on a phone, where the buttons go under the text). Closing it in
one window closes it in every window (`POST /api/reminders/{id}/seen`, then
`Status.reminders.unseen` falls). The chat it belongs to
is read again so the reminder's message appears there without a reload. A reminder's message in
a chat has Copy and Delete, but no Retry and no thumbs: it isn't a reply.

**Search inside chats** (`ui/sidebar.js`). The search box still filters titles at once. From two
characters on, after 250 ms without typing, it also asks `GET /api/chats/search` and lists the
chats that have the words in their text under **Found in the text**, each with one line of the
passage (`.chat-snippet`, two lines at most; the row is a grid, so a long name keeps its line
beside the project's name). The PC counts the word being typed from its first letters on, so
results appear while typing. A chat already listed by its title is not listed twice; a chat the
PC found by its title with the words in another order (`inTitle`) joins the titles. The empty
state ("No chats match") waits until the text search has answered.

## Oracle 3.0: quick jump, keyboard shortcuts, drafts, Appearance

Look and everyday comfort; nothing here needs anything new from the PC. As everywhere, the words
and decisions are in pure modules (no DOM; `tests/web/polish.test.mjs`) and the page parts build
on them. All new files are in `sw.js`'s `SHELL`.

* **Quick jump** (`ui/palette.js`, ranking in `ui/paletterank.js`): `Ctrl+K` / `⌘K` from anywhere
  (it used to put the keyboard in the sidebar's search; the same keys close it again, as does Esc).
  A 620 px dialog high on the screen (`.palette`, the usual scrim) with one search box
  (`role="combobox"`, `aria-activedescendant`) and a `listbox` in groups. Empty: **Recent chats**
  (6, not the open one) and the common actions. Typing: **Chats** by name, **Found in your chats**
  (the PC's text search, `GET /api/chats/search`, after the sidebar's 250 ms pause, with the
  passage as the row's second text), **Projects**, **Actions** (New chat, Go to Projects, Download
  this chat as Markdown, Copy the last reply, Star / Unstar this chat, Keyboard shortcuts, Show /
  Hide the sidebar, Change text size or chat width), **Models** ("Use …", models that can't run
  here left out, the loaded one tagged **In use**) and **Settings: …** for every page this device
  has. Each word typed must match: exact, start of the text, start of a word, anywhere, then (for
  two letters or more) the letters in order close together; the name counts more than keywords.
  ↑/↓, PageUp/PageDown move (the pointer too), Enter opens. The box takes the keyboard at once, so
  letters typed right after `Ctrl+K` are not lost. Rows are 40 px (48 px under 900 px, where the
  dialog sits at the top and the foot line with the keys is left out); without a mouse the rows'
  key hints are hidden too.
* **Keyboard shortcuts** (`ui/shortcuts.js`): `Ctrl+/` / `⌘/`, the quick jump, or Settings →
  General → **Keyboard shortcuts → Show** (desktop only) open one calm dialog listing every
  shortcut in three groups (Anywhere, Message box, Lists and menus) with keycaps (`.kbd-key`); the
  keys follow the computer (⌘ ⌥ on a Mac) and the "Enter to send" setting. The dialog itself takes
  the keyboard when it opens, so nothing looks pressed; `Ctrl+/` again or Esc closes it.
* **Previous / next chat**: `Alt+↑` / `Alt+↓` (`⌥` on a Mac) open the chat above or below the open
  one in the sidebar's order (from the new-chat screen, ↓ opens the first). Not while a dialog or
  menu is open, nor while the keyboard is in a field that has text (the keys move through it there).
* **A draft per chat** (`ui/drafts.js`): before 3.0 the words left in the message box went along
  into every other chat. Now they belong to the place they were typed in (`chat:<id>`, or `new`
  for the new-chat screen), kept on this device in `localStorage` (`oracle.drafts`; at most 40
  places, 20,000 characters each, forgotten after 30 days) 400 ms after the last key, and at once
  when the chat is left or the page hidden. They come back when the chat is opened again, after a
  reload too; sending clears them. A new chat's draft moves to its address with its first message.
  Pictures in the box come back only while the page stays open. Signing out clears every draft.
* **Settings → Agents** (`ui/agents.js`, words in `ui/agentstate.js`; Oracle 3.13): two switches, a choice per API key,
  the machines now and the requests that moved. Paired devices see it; only the computer itself changes it.
* **Settings → Appearance** (`ui/appearance.js`, a page between General and Personality): a small
  preview (a question, a reply, a long code line), then **On this device**: **Text size** (Small
  15 px / Default 16 px / Large 18 px, the token `--fs-msg` for message text and its headings),
  **Chat width** (Standard 768 px / Wide 960 px, `--content-w`, which also moves the composer and
  the background animation's clear column) and **Long code lines** (Scroll / Wrap); kept in
  `localStorage` (`oracle.textSize`, `oracle.chatWidth`, `oracle.codeWrap`) as classes on `<html>`
  (`text-small`, `text-large`, `chat-wide`, `code-wrap`) set as soon as `app.js` runs, so a phone
  and a big monitor can differ. **On all your devices**: **Background animation**, moved here from
  General.
* **Wrap on a code block**: the icon button left of Copy wraps that block's long lines
  (`data-wrap="on"/"off"` on `.md-code` when it differs from the device's choice; one click
  listener for every block, `initCodeBlocks`). On a phone the button is 44 px wide with a 44 px
  tall area (the code head is 44 px there, since the block clips what sticks out).
* **Download as Markdown** (`ui/exportchat.js`): in the chat's title menu and the quick jump. The
  file (`<title>.md`, a name safe on Windows and macOS) has the title, when it was saved, then each
  message under **You** or **Oracle** (model name, date and time), pictures as "[2 pictures]", and
  the web pages a reply cited; thinking and tool steps stay out. Made in the page from the chat it
  has (a `Blob` and `a[download]`); on an iPhone's Home Screen app iOS shows the file first, and
  Share → Save to Files keeps it.
* **When a reply was written**: the time in the reply's actions row (`time.msg-time`: "9:41 AM",
  or "Dec 18, 9:41 AM" on another day, with the year when it differs), the full date as its
  tooltip.
* **New messages ease in**: the question and the reply that a send adds fade in over
  `--t-panel` (`.msg.is-entering`, removed when the animation ends). Opening a chat draws it at
  once, and nothing moves under `prefers-reduced-motion`.

## Oracle 3.6: Google

Shown only when `Status.features` has `"google"`. `ui/googlestate.js` is the pure part (words,
which step of the setup comes next, usage lines; `tests/web/googlestate.test.mjs`), `ui/google.js`
draws **Settings → Tools → Google**: the file, **Sign in**, one switch each for Gmail, Calendar and
Drive, and the Maps key (a password box that is emptied after saving; the page never gets the key
back). On another device it is words, not controls. Both files are in `sw.js`'s `SHELL`.

* **Steps** of kind `mail`, `calendar` and `drive` have icons. A question with `askOnce` shows
  **Allow** and **Don’t allow** only, and its text as plain wrapped lines in place of a diff.

## Oracle 3.4: live information

Shown only when `Status.features` has `"live"` (`liveSupported` in `ui/livestate.js`, the pure
part: the words, the choices and the decisions, tested in `tests/web/livestate.test.mjs`).
`ui/live.js` draws. Both files are in `sw.js`'s `SHELL`.

* **Settings → Tools → Live information**: the switch **Live information** with one sentence on
  what it does; **Your location** as a choice of three (`Find it automatically`, `I’ll type it`,
  `Don’t use my location`) with a line under it that says what the choice means; for the typed
  choice a text box (`A city, an address or a postal code`, 120 characters, saved on Enter or
  when the box is left); a status line with a dot (`locationView`: the place in use and the
  PC's sentence about it, `Finding where you are…` with a pulsing dot while the PC looks, an
  amber dot when there is no place and something can be done about it) and **Check again**
  (`POST /api/live/locate`); **Units** (`Automatic`, `°F and miles`, `°C and kilometers`; under
  Automatic the line says which are in use now). A paragraph names every service a lookup can
  go to (`T.services`; a test reads `oracle/live/net.py` and fails when a service is added
  without being named there), and a last line says what a model needs.
* **Asking again while the PC looks**: `GET /api/live/status` answers at once with
  `looking: true`; the page asks again every 1.5 s, at most 20 times, and again when the page
  comes back to the front or the settings change.
* **On another device** the switch and the location are words, not controls (`pcOnlyNote`), the
  lines say that one location serves every device (`T.modeDescAway`), and what is in use is the
  PC's word (`inUse`), not the device's own copy of the settings. Units can be changed anywhere.
* **A machine that shows another machine's chats** (`Status.sync.state == "linked"`) gets one
  more line: those chats use the home machine's location and settings (`T.linked`).
* **Steps** (`ui/steps.js`): the kinds `weather`, `places`, `route`, `clock`, `money`, `scores`
  and `news` have icons of their own (`cloudSun`, `pin`, `route`, `clock`, `banknote`, `trophy`,
  `news` in `ui/icons.js`). In the summary of the work, a kind of lookup that was tried and
  never worked reads `Couldn't check the weather` and is marked like `Web search didn't work`
  (`FAILED_PHRASES`; the PC's list is `_LIVE_FAILED` in `oracle/tools/prompt.py`), and the
  quiet line under the reply says the same in a sentence.
* **Web search's services** (Settings → Tools → Search services): the list comes from
  `GET /api/web/status` in the order they are tried, Parallel first since 3.11 (the switch `searchServices`); the note under
  it (`WEB_ORDER`) says that Oracle always says it is Oracle and that a service that refuses
  programs is left alone for half an hour.
* `tools/ui_preview.py` plays all of it without a PC: `/__preview/live?state=…` decides how
  finding the place ends (`found`, `unsure`, `failed`, `offline`), and prompts such as
  "weather", "near me" and "weather down" play a lookup's steps; the smoke part `live` clicks
  through the group as the PC and as a paired phone.

## Oracle 3.10: what came from the native Windows app

The owner wants the classic look, so everything new sits in a menu, a dialog or a row that was there.

* `temporary.js`: a row in the "+" menu of a new chat and its pill (`addToolRow`, `addToolPill`), one line above
  the conversation, and the deletion eight seconds after leaving. No draft of such a chat is kept.
* `shownrequest.js` (no DOM): what a waiting request shows. Keys are covered (**Show** uncovers them), unseen
  characters are written out as `⟦U+…⟧`, and a covered part that could be a command must be shown before
  Allow works. `steps.js` draws it.
* `speed.js`: the rows in a model's settings. `documents.js`: all artifacts, from the quick jump.
* `coverReply` (`shownrequest.js`) covers keys in a reply before it is drawn, also while it is written (an end that
  may become a key waits); `replyText` in `chat.js` is what Copy and Read aloud use. The chat itself is unchanged.
* `linkcheck.js`: every link in a reply opens through `openChecked`. `separatesearch.js`: a search outside every
  chat. `serverstart.js`: the always-on Mac's row in Settings → Machines.
* `textfile.js` (no DOM): a file's words for the message. `draftpics.js`: draft pictures, in IndexedDB.
* `photoview.js`: a photo of a message, large (click it in the message box or in a sent message; arrows, Save, Esc).
  Its rules are in `photostate.js` (no DOM), with those for which files are pictures: HEIC and TIFF go to
  `POST /api/pictures` first, because the browser can't draw them.
* `frame` in `app.js` is what the quick jump and the shortcuts share. `composer.has(part)` and `press(part)` use
  the message box's own buttons. Ctrl+Shift+Y puts the keyboard on the text of the question or on "Don't
  allow", never on a button that allows.
* Page test: the parts `unify` and `unify-phone`.

## Quality bar (check before calling it done)

Review screenshots of every screen at 1440 × 900 and on an iPhone 15 Pro viewport and fix anything
that fails: consistent spacing and alignment on the 4 px grid; no text touching edges; no
overflowing or clipped labels (long chat titles, long model names, long code lines); balanced
empty states; every icon button has a tooltip and the same visual weight; hover/focus/disabled
states visible but subtle; nothing looks like a default browser control (selects, sliders,
checkboxes, scrollbars, file inputs are all styled); colours only from the token table; the
Matrix nod is noticeable but quiet. If something would look out of place in a polished commercial
app, it is wrong.
