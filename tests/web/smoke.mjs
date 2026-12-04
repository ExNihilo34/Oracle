// End-to-end smoke test of the web app against tools/ui_preview.py (a fake of the whole API).
//
//   node tests/web/smoke.mjs
//
// Starts the preview server on free ports, drives Chromium at 1440x900 (desktop) and as an
// iPhone 15 Pro, and checks: no console errors (the preview sends the real gateway's
// Content-Security-Policy), pairing (wrong code, then #pair=ABCD-EFGH), first-run setup, setup
// closing by itself when it was finished elsewhere, streaming markdown (code block + copy, table),
// thinking collapse/expand, Stop, errors, model switch with progress, sidebar
// search/rename/star/delete, every settings tab, the PC-only controls (shown on the PC, hidden on a
// paired device, which may only rename or remove itself), creating an API key (shown once, no
// cookie), the connection banner, the phone drawer (button + edge swipe) and the composer above the
// on-screen keyboard.
//
// It also plays through what goes wrong in real use: Enter / Shift+Enter, Retry, attaching a picture
// and a failed send, Stop during a slow send, a second message during a slow one, a reply whose
// connection stalls, another device writing in the open chat, renaming while the list refreshes,
// Undo with the keyboard, settings saved (also after Oracle restarted), unsaved model settings,
// downloads that stop half-way, a failed llama.cpp install, and the sizes of what a finger taps on.
//
// The phone part runs in Chromium with an iPhone profile, and again in WebKit (Safari's engine)
// when Playwright has it installed ("npx playwright install webkit"). The last part runs the page
// against the real Oracle gateway with tools/mockllama.py in place of llama.cpp.
//
// Screenshots go to $ORACLE_SHOTS (default /tmp/claude-0/oracle-shots/). Exits non-zero on any
// failure. Needs Playwright with Chromium already installed and Python with Oracle's requirements
// ($ORACLE_PYTHON to pick the interpreter). ORACLE_SMOKE_ONLY=name[,name] runs only those parts
// (setup, elsewhere, app, behaviour, problems, paired, phone, real).
import { createRequire } from 'node:module';
import { spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const SHOTS = process.env.ORACLE_SHOTS || '/tmp/claude-0/oracle-shots';
const PAIR_CODE = 'ABCD-EFGH';

let playwright;
try {
  playwright = await import('playwright');
} catch {
  playwright = require('playwright'); // global install found through NODE_PATH
}
const { chromium, webkit, devices } = playwright.default || playwright;

// ---------------------------------------------------------------------------------------------
// Harness
// ---------------------------------------------------------------------------------------------

const failures = [];
let passed = 0;
const log = (...a) => console.log(...a);

async function step(page, prefix, name, fn) {
  const t0 = Date.now();
  try {
    await fn();
    passed++;
    log(`  ok   ${prefix} ${name} (${Date.now() - t0} ms)`);
  } catch (err) {
    failures.push(`${prefix} ${name}: ${err.message.split('\n')[0]}`);
    log(`  FAIL ${prefix} ${name}: ${err.message.split('\n').slice(0, 12).join(' | ')}`);
    try { await page.screenshot({ path: path.join(SHOTS, `${prefix}-FAIL-${name.replace(/\W+/g, '-')}.png`) }); } catch { /* page gone */ }
  }
}

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

async function shot(page, prefix, name) {
  await page.waitForTimeout(250); // let transitions settle
  await page.screenshot({ path: path.join(SHOTS, `${prefix}-${name}.png`) });
}

function findPython() {
  const home = os.homedir();
  const candidates = [
    process.env.ORACLE_PYTHON, process.env.PYTHON,
    path.join(ROOT, '.venv', 'bin', 'python'), path.join(ROOT, '.venv', 'Scripts', 'python.exe'),
    path.join(home, '.venv-oracle', 'bin', 'python'), path.join(ROOT, '..', '.venv-oracle', 'bin', 'python'),
    'python3', 'python',
  ].filter(Boolean);
  for (const exe of candidates) {
    const r = spawnSync(exe, ['-c', 'import aiohttp, segno'], { stdio: 'ignore' });
    if (r.status === 0) return exe;
  }
  throw new Error('No Python with aiohttp and segno found. Set ORACLE_PYTHON.');
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

const servers = [];
async function startPreview(python, flags = []) {
  const port = await freePort();
  const proc = spawn(python, [path.join(ROOT, 'tools', 'ui_preview.py'), '--port', String(port), ...flags], {
    cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'],
  });
  servers.push(proc);
  let out = '';
  proc.stdout.on('data', (d) => { out += d; });
  proc.stderr.on('data', (d) => { out += d; });
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) {
    if (proc.exitCode !== null) throw new Error(`ui_preview exited early:\n${out}`);
    try {
      const res = await fetch(`${base}/api/ping`);
      if (res.ok) return base;
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error(`ui_preview did not start:\n${out}`);
}

/** Collects console errors and page errors; `allow` patterns are ignored while set. */
function watchConsole(page, prefix) {
  // Safari's engine says this about index.html's viewport tag; it then ignores the key it doesn't
  // know, which is what the page wants there (the key is for Chrome on Android).
  const w = { errors: [], allow: [/Viewport argument key "interactive-widget" not recognized/] };
  page.on('console', (m) => {
    if (m.type() !== 'error') return;
    const text = m.text();
    if (w.allow.some((re) => re.test(text))) return;
    w.errors.push(text);
    log(`  console error (${prefix}): ${text}`);
  });
  page.on('pageerror', (e) => {
    w.errors.push(`pageerror: ${e.message}`);
    log(`  page error (${prefix}): ${e.message}`);
  });
  return w;
}

const composer = (page) => page.locator('.composer-input');
const lastAssistant = (page) => page.locator('.msg-assistant').last();

async function sendMessage(page, text) {
  await composer(page).click();
  await composer(page).fill(text);
  await page.locator('.send-btn').click();
}

async function waitReplyDone(page, timeout = 20000) {
  await page.waitForFunction(() => {
    const m = [...document.querySelectorAll('.msg-assistant')].pop();
    return m && !m.querySelector('.stream-dot') && !document.querySelector('.send-btn.is-stop');
  }, null, { timeout });
}

async function openRowMenu(page, title) {
  const row = page.locator('.chat-row', { hasText: title }).first();
  await row.hover();
  await row.locator('.chat-more').click();
  await page.locator('.popover [role="menuitem"], .sheet [role="menuitem"]').first().waitFor();
}

async function clickMenuItem(page, label) {
  await page.locator('.popover, .sheet').getByRole('menuitem', { name: label, exact: true }).click();
}

/** POST to a preview dev helper or the API from outside the page (the preview trusts it as the PC). */
async function postJSON(base, urlPath, body = {}) {
  const res = await fetch(`${base}${urlPath}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error(`${urlPath}: ${res.status}`);
  return res.json();
}

async function openSettingsTab(page, tab) {
  if (!(await page.locator('.settings').count())) {
    await page.locator('.account-row').click();
    await page.locator('.settings').waitFor();
  }
  await page.locator(`.settings-tab[data-tab="${tab}"]`).click();
  await page.waitForURL(new RegExp(`#/settings/${tab}`));
  await page.locator('.settings-page h1').first().waitFor();
}

const pageText = (page) => page.locator('.settings-page').innerText();

// ---------------------------------------------------------------------------------------------
// Desktop: pairing + first run
// ---------------------------------------------------------------------------------------------

async function desktopSetup(browser, base) {
  const P = 'desktop';
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  ctx.setDefaultTimeout(10000);
  const page = await ctx.newPage();
  const con = watchConsole(page, P);

  await step(page, P, 'loading skeleton', async () => {
    let delayed = false;
    await page.route('**/api/auth', async (route) => {
      if (!delayed) { delayed = true; await new Promise((r) => setTimeout(r, 1200)); }
      await route.continue().catch(() => {});
    });
    await page.goto(`${base}/`);
    await page.locator('.app.is-booting .skel-composer').waitFor();
    await shot(page, P, 'loading');
    await page.locator('#pair-code').waitFor();
    await page.unroute('**/api/auth');
  });

  await step(page, P, 'pairing screen + wrong code', async () => {
    await page.locator('#pair-code').waitFor();
    // This is the PC itself (pairing required): the page can't make a code, the tray icon can.
    const hint = await page.locator('#pair-msg .field-hint').innerText();
    assert(/right-click the Oracle icon in the taskbar/.test(hint), `the PC is not told where to get a code: ${hint}`);
    await shot(page, P, 'pairing');
    con.allow.push(/status of 400/);
    await page.locator('#pair-code').fill('zzzz9999');
    assert(await page.locator('#pair-code').inputValue() === 'ZZZZ-9999', 'code is not formatted as ABCD-EFGH');
    await page.locator('form button[type="submit"]').click();
    await page.locator('#pair-error:not([hidden])').waitFor();
    await shot(page, P, 'pairing-error');
    con.allow.pop();
  });

  // A fresh page with the link the QR code encodes: pairs by itself.
  const page2 = await ctx.newPage();
  const con2 = watchConsole(page2, P);
  await page.close();

  await step(page2, P, 'pair via #pair= link', async () => {
    await page2.goto(`${base}/#pair=${PAIR_CODE}`);
    await page2.locator('.onboard').waitFor({ timeout: 10000 });
  });

  await step(page2, P, 'onboarding', async () => {
    await page2.getByRole('button', { name: 'Get started' }).waitFor();
    await page2.waitForTimeout(400);
    await shot(page2, P, 'onboarding-1-welcome');
    await page2.getByRole('button', { name: 'Get started' }).click();
    const install = page2.getByRole('button', { name: 'Install llama.cpp' });
    const cont = page2.getByRole('button', { name: 'Continue' });
    await Promise.race([install.waitFor(), cont.waitFor()]);
    await shot(page2, P, 'onboarding-2-engine');
    if (await install.isVisible()) {
      // The button that was pressed stays where it is, and keeps the keyboard, through all three
      // states of this step (choose, installing, installed).
      const primaryTop = () => page2.locator('.onboard-actions .btn-primary').evaluate((b) => Math.round(b.getBoundingClientRect().top));
      const top0 = await primaryTop();
      await install.focus();
      await page2.keyboard.press('Enter');
      await page2.locator('.install-status').waitFor();
      const bar = page2.locator('.install-status').getByRole('progressbar');
      assert(await bar.getAttribute('aria-label') === 'Installing llama.cpp', 'the install progress bar has no name');
      const barEl = await bar.elementHandle();
      await page2.waitForTimeout(1200);
      assert(await barEl.evaluate((el) => el.isConnected), 'the install step is rebuilt on every progress update');
      assert(await primaryTop() === top0, `the button moved when the install started (${top0} -> ${await primaryTop()})`);
      assert(await focusIs(page2, '.onboard-actions .btn-primary'), 'the keyboard was dropped when the install started');
      await shot(page2, P, 'onboarding-2-installing');
      await cont.waitFor({ timeout: 15000 });
      assert(await primaryTop() === top0, `the button moved when the install finished (${top0} -> ${await primaryTop()})`);
      assert(await focusIs(page2, '.onboard-actions .btn-primary'), 'the keyboard was dropped when the install finished');
      await shot(page2, P, 'onboarding-2-installed');
    }
    await cont.click();
    await page2.locator('.choice').first().waitFor();
    await page2.waitForTimeout(300);
    await shot(page2, P, 'onboarding-3-model');
    // In a window too short for the list, Back and Continue stay at the bottom edge and nothing
    // of the list shows through underneath them.
    await page2.setViewportSize({ width: 1440, height: 560 });
    await page2.waitForTimeout(150);
    const bar = await page2.evaluate(() => {
      const scroller = document.querySelector('.screen');
      const r = document.querySelector('.onboard-actions').getBoundingClientRect();
      const below = document.elementFromPoint(r.left + 40, innerHeight - 6);
      return { scrolls: scroller.scrollHeight > scroller.clientHeight + 1, bottom: Math.round(r.bottom), height: innerHeight,
        below: below?.closest('.onboard-actions') ? '' : `${below?.tagName}.${below?.className}` };
    });
    assert(bar.scrolls, 'step 3 fits a 560 px window: the check below would not see the bar stick');
    assert(bar.bottom === bar.height, `the Back/Continue bar ends at ${bar.bottom} of ${bar.height}`);
    assert(!bar.below, `the list shows below the Back/Continue bar (${bar.below})`);
    await shot(page2, P, 'onboarding-3-short-window');
    await page2.setViewportSize({ width: 1440, height: 900 });
    const next = page2.getByRole('button', { name: 'Continue' });
    if (await next.isDisabled()) {
      // Nothing on disk yet: download the first recommendation.
      const key = await page2.locator('.choice[data-focus-key^="dl:"]').first().getAttribute('data-focus-key');
      const first = page2.locator(`.choice[data-focus-key="${key}"]`);
      // Started with the keyboard: focus stays in the row (on Cancel, where Download was).
      await first.getByRole('button', { name: 'Download', exact: true }).focus();
      await page2.keyboard.press('Enter');
      await first.locator('.card-progress').waitFor();
      assert(await focusIs(page2, `.choice[data-focus-key="${key}"] button`), 'the keyboard was dropped when the download started');
      // A download that stops says why, and offers to continue or to delete what is there.
      await previewHelper(base, 'fail-downloads');
      await first.locator('.dl-note', { hasText: 'The download stopped' }).waitFor();
      await first.getByRole('button', { name: /Delete partial files/ }).waitFor();
      await page2.mouse.move(200, 500);
      await shot(page2, P, 'onboarding-3-download-failed');
      await first.getByRole('button', { name: 'Continue download' }).click();
      await first.locator('.card-progress').waitFor();
      await page2.waitForTimeout(1200);
      await shot(page2, P, 'onboarding-3-downloading');
      await page2.waitForFunction(() => [...document.querySelectorAll('.onboard-actions .btn-primary')].some((b) => !b.disabled), null, { timeout: 15000 });
      // The model that just arrived is chosen, and Continue is on screen without scrolling.
      const radio = page2.locator('.choice[role="radio"]').first();
      await radio.waitFor();
      assert(await radio.getAttribute('aria-checked') === 'true', 'the downloaded model is drawn unselected');
      const box = await next.boundingBox();
      assert(box.y + box.height <= 900, `Continue is below the window (${Math.round(box.y)}..${Math.round(box.y + box.height)} of 900)`);
      await shot(page2, P, 'onboarding-3-downloaded');
    }
    await next.click();
    await page2.getByRole('button', { name: 'Start chatting' }).waitFor();
    await shot(page2, P, 'onboarding-4-done');
    await page2.getByRole('button', { name: 'Start chatting' }).click();
    await composer(page2).waitFor();
    assert(page2.url().includes(`#pair=${PAIR_CODE}`), 'the #pair= code should stay in the URL until the first chat');
  });

  await step(page2, P, 'no console errors (setup)', async () => {
    const all = [...con.errors, ...con2.errors];
    assert(all.length === 0, `console errors: ${all.join(' | ')}`);
  });
  await ctx.close();
}

// ---------------------------------------------------------------------------------------------
// Desktop: the app
// ---------------------------------------------------------------------------------------------

async function desktopApp(browser, base) {
  const P = 'desktop';
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  ctx.setDefaultTimeout(10000);
  await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: base });
  const page = await ctx.newPage();
  const con = watchConsole(page, P);

  await step(page, P, 'new chat', async () => {
    await page.goto(`${base}/`);
    await composer(page).waitFor();
    await page.locator('.chat-row').first().waitFor();
    await page.waitForTimeout(700); // greeting decode
    const greet = await page.locator('.greeting').innerText();
    assert(/^Good (morning|afternoon|evening|night)/.test(greet), `unexpected greeting "${greet}"`);
    await shot(page, P, 'new-chat');
    // The service worker (the app shell for the Home Screen app) registers under the page's policy.
    await page.waitForFunction(() => navigator.serviceWorker.getRegistration().then((r) => !!r), null, { timeout: 5000 });
  });

  await step(page, P, 'streaming markdown', async () => {
    await sendMessage(page, 'Show me what you can do with markdown');
    await page.waitForURL(/#\/chat\//);
    await page.locator('.stream-dot').first().waitFor({ timeout: 5000 });
    await shot(page, P, 'streaming');
    await waitReplyDone(page);
    const msg = lastAssistant(page);
    await msg.locator('.md-code pre code').first().waitFor();
    await msg.locator('.md-table table').waitFor();
    assert(await msg.locator('.md-code .md-code-lang').first().innerText() !== '', 'code block has no language label');
    await page.mouse.move(700, 450);
    await shot(page, P, 'chat');
    // Small typography: the quote's bar is as long as its text, and checklist text lines up with bullets.
    const geo = await msg.locator('.msg-body').evaluate((md) => {
      const textLeft = (el) => {
        const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        let node = walker.nextNode();
        while (node && !node.textContent.trim()) node = walker.nextNode();
        const range = document.createRange();
        range.selectNodeContents(node);
        return range.getClientRects()[0].left;
      };
      const quote = md.querySelector('blockquote');
      const q = quote.getBoundingClientRect();
      const range = document.createRange();
      range.selectNodeContents(quote);
      const lines = [...range.getClientRects()];
      return {
        above: Math.min(...lines.map((r) => r.top)) - q.top,
        below: q.bottom - Math.max(...lines.map((r) => r.bottom)),
        bullet: textLeft(md.querySelector('ul > li:not(.md-task)')),
        task: textLeft(md.querySelector('li.md-task .md-task-body')),
      };
    });
    assert(Math.abs(geo.above - geo.below) <= 1.5, `the quote bar is lopsided: ${geo.above.toFixed(1)}px above the text, ${geo.below.toFixed(1)}px below`);
    assert(Math.abs(geo.bullet - geo.task) <= 0.6, `checklist text starts at ${geo.task.toFixed(1)}, bullet text at ${geo.bullet.toFixed(1)}`);
  });

  await step(page, P, 'code copy button', async () => {
    const btn = lastAssistant(page).locator('.md-code-copy').first();
    await btn.click();
    await page.waitForFunction(() => /Copied/.test(document.querySelector('.msg-assistant:last-of-type .md-code-copy, .md-code-copy')?.textContent || '') ||
      [...document.querySelectorAll('.md-code-copy')].some((b) => /Copied/.test(b.textContent)), null, { timeout: 3000 });
    const clip = await page.evaluate(() => navigator.clipboard.readText().catch(() => ''));
    assert(clip.length > 10, 'clipboard is empty after Copy');
  });

  await step(page, P, 'message actions + stats', async () => {
    const msg = lastAssistant(page);
    await msg.hover();
    await msg.locator('.msg-actions').waitFor();
    assert(/tok\/s/.test(await msg.locator('.msg-stats').innerText()), 'stats line missing tok/s');
    await shot(page, P, 'message-actions');
  });

  await step(page, P, 'thinking collapse and expand', async () => {
    await sendMessage(page, 'Please think about the best way to learn piano');
    await page.locator('.thinking-label.is-live').waitFor({ timeout: 5000 });
    await shot(page, P, 'thinking-live');
    await waitReplyDone(page);
    const toggle = lastAssistant(page).locator('.thinking-toggle');
    assert(/Thought for/.test(await toggle.innerText()), 'thinking label did not settle');
    assert(await toggle.getAttribute('aria-expanded') === 'false', 'thinking should be collapsed by default');
    await toggle.click();
    await lastAssistant(page).locator('.thinking-body').waitFor();
    assert(await toggle.getAttribute('aria-expanded') === 'true', 'thinking did not expand');
    await shot(page, P, 'thinking-expanded');
    await toggle.click();
    assert(await toggle.getAttribute('aria-expanded') === 'false', 'thinking did not collapse');
  });

  await step(page, P, 'stop', async () => {
    await sendMessage(page, 'Give me a long answer about gardening');
    await page.locator('.send-btn.is-stop').waitFor();
    await page.waitForTimeout(900);
    await shot(page, P, 'generating');
    await page.locator('.send-btn.is-stop').click();
    await lastAssistant(page).locator('.msg-stopped').waitFor({ timeout: 5000 });
    await page.waitForFunction(() => !document.querySelector('.send-btn.is-stop'));
    await shot(page, P, 'stopped');
  });

  await step(page, P, 'reply error', async () => {
    await sendMessage(page, 'please fail');
    await lastAssistant(page).locator('.msg-notice').waitFor({ timeout: 8000 });
    await shot(page, P, 'reply-error');
  });

  await step(page, P, 'model picker switch with progress', async () => {
    await page.locator('.composer .model-btn').click();
    await page.locator('.model-picker .mp-row').first().waitFor();
    await shot(page, P, 'model-picker');
    await page.locator('.model-picker .mp-row', { hasText: 'Llama 3.3 8B' }).click();
    await page.locator('.composer-status', { hasText: /Loading/ }).waitFor({ timeout: 3000 });
    await page.locator('.model-btn-ring:not([hidden])').waitFor({ timeout: 3000 });
    await page.waitForTimeout(600);
    await shot(page, P, 'model-loading');
    await page.locator('.toast', { hasText: 'Switched to Llama 3.3 8B' }).waitFor({ timeout: 8000 });
    assert(/Llama 3\.3 8B/.test(await page.locator('.composer .model-btn').innerText()), 'model button did not update');
    await shot(page, P, 'model-switched');
  });

  await step(page, P, 'sidebar search', async () => {
    await page.locator('.search input').fill('lisbon');
    await page.waitForTimeout(150);
    const rows = await page.locator('.chat-list .chat-row').count();
    assert(rows === 1, `search should leave 1 row, got ${rows}`);
    await shot(page, P, 'search');
    await page.locator('.search input').fill('zzzz-no-such-chat');
    await page.waitForTimeout(150);
    await shot(page, P, 'search-empty');
    await page.locator('.search input').fill('');
  });

  await step(page, P, 'rename chat', async () => {
    await openRowMenu(page, 'Plan a weekend in Lisbon');
    await shot(page, P, 'row-menu');
    await clickMenuItem(page, 'Rename');
    const input = page.locator('.chat-rename');
    await input.waitFor();
    await input.fill('Lisbon trip');
    await input.press('Enter');
    await page.locator('.chat-row', { hasText: 'Lisbon trip' }).waitFor();
  });

  await step(page, P, 'star chat', async () => {
    await openRowMenu(page, 'Lisbon trip');
    await clickMenuItem(page, 'Star');
    await page.waitForFunction(() => {
      const labels = [...document.querySelectorAll('.chat-list .list-label')];
      const starred = labels.find((l) => /Starred/.test(l.textContent));
      if (!starred) return false;
      // The starred group is the section that contains the label.
      const group = starred.closest('.list-group') || starred.parentElement;
      return /Lisbon trip/.test(group.textContent);
    }, null, { timeout: 3000 });
  });

  await step(page, P, 'delete chat', async () => {
    await openRowMenu(page, 'Recipe ideas for dinner');
    await clickMenuItem(page, 'Delete');
    await page.locator('[role="alertdialog"]').waitFor();
    await shot(page, P, 'delete-confirm');
    await page.locator('[role="alertdialog"]').getByRole('button', { name: 'Delete' }).click();
    await page.locator('.chat-row', { hasText: 'Recipe ideas for dinner' }).waitFor({ state: 'detached' });
    await page.locator('.toast', { hasText: 'Chat deleted' }).waitFor();
  });

  await step(page, P, 'long title + chat menu', async () => {
    await page.locator('.chat-link', { hasText: 'A really long title' }).click();
    await page.locator('.msg-assistant').first().waitFor();
    await page.waitForTimeout(300);
    await shot(page, P, 'long-title');
    const over = await page.evaluate(() => {
      const t = document.querySelector('.topbar-title');
      return t ? t.getBoundingClientRect().right > document.querySelector('.main').getBoundingClientRect().right : true;
    });
    assert(!over, 'top bar title overflows');
  });

  await step(page, P, 'settings tabs', async () => {
    await page.locator('.account-row').click();
    await page.locator('.settings').waitFor();
    for (const tab of ['general', 'models', 'iphone', 'remote', 'engine', 'logs', 'about']) {
      await page.locator(`.settings-tab[data-tab="${tab}"]`).click();
      await page.waitForURL(new RegExp(`#/settings/${tab}`));
      await page.locator('.settings-page h1').first().waitFor();
      await page.waitForTimeout(tab === 'iphone' || tab === 'logs' ? 700 : 300);
      await shot(page, P, `settings-${tab}`);
    }
    await page.locator('.settings-tab[data-tab="models"]').click();
    await page.locator('.settings-page .segmented [data-value="download"]').click();
    await page.waitForURL(/#\/settings\/models\/download/);
    await page.locator('.card').first().waitFor();
    await page.waitForTimeout(300);
    await shot(page, P, 'settings-models-download');
    await page.locator('.settings-page .segmented [data-value="installed"]').click();
    await page.waitForURL(/#\/settings\/models$/);
    await page.locator('.settings-page .row.is-clickable').first().click();
    await page.waitForURL(/#\/settings\/models\/model:/);
    await page.waitForTimeout(300);
    await shot(page, P, 'settings-model-detail');
    await page.keyboard.press('Escape');
    await page.locator('.settings').waitFor({ state: 'detached' });
    assert(!/settings/.test(page.url()), 'closing settings should leave the settings URL');
  });

  await step(page, P, 'PC-only controls on the PC', async () => {
    await openSettingsTab(page, 'general');
    await page.getByRole('switch', { name: 'Start with Windows' }).waitFor();
    assert(await page.locator('.settings-page .pc-only-note').count() === 0, 'the PC should not see "change this on the PC" notes');
    await openSettingsTab(page, 'models');
    await page.locator('.settings-page form.add-row input[aria-label="Folder path"]').waitFor();
    await openSettingsTab(page, 'iphone');
    // Remote access is off: no code and no QR yet (it would point at 127.0.0.1, which an iPhone
    // can't open), only the place where they will be.
    await page.locator('.settings-page .warn-card').waitFor();
    await page.locator('.qr-tile.is-off').waitFor();
    assert(await page.locator('.qr-tile img').count() === 0, 'a QR code is shown while remote access is off');
    assert(!/[A-Z0-9]{4}-[A-Z0-9]{4}/.test(await page.locator('.pair-code').innerText()), 'a pairing code is shown while remote access is off');
    assert(/once remote access is on/.test(await page.locator('.pair-expiry').innerText()), 'nothing says when the code appears');
    assert(await page.getByRole('button', { name: /new code/i }).count() === 0 || !(await page.getByRole('button', { name: /new code/i }).isVisible()), '"New code" is offered while remote access is off');
    await page.getByRole('button', { name: 'Create an API key' }).waitFor();
    await page.getByRole('switch', { name: 'Require pairing on this PC' }).waitFor();
    // Every paired device can be renamed or removed from the PC.
    await page.locator('.settings-page .device-row').first().waitFor();
    const rows = await page.locator('.settings-page .device-row').count();
    const menus = await page.locator('.settings-page .device-row [aria-label^="Options for"]').count();
    assert(rows >= 2 && menus === rows, `the PC should have options for all ${rows} devices, found ${menus}`);
    await openSettingsTab(page, 'remote');
    await page.locator('.settings-page .segmented [data-value="tailscale"]').waitFor();
    await openSettingsTab(page, 'engine');
    await page.locator('.settings-page').getByText('Install or update', { exact: true }).waitFor();
    assert(await page.locator('.settings-page .pc-only-note').count() === 0, 'llama.cpp page shows a PC-only note on the PC');
  });

  await step(page, P, 'create an API key (shown once)', async () => {
    // Remote access on (the fake asks for HTTPS first, then it's on), so the key comes with both addresses.
    await postJSON(base, '/api/remote', { mode: 'tailscale' });
    await postJSON(base, '/api/remote', { mode: 'tailscale' });
    await openSettingsTab(page, 'iphone');
    await page.locator('.settings-page .warn-card').waitFor({ state: 'detached' }); // "Remote access is off" is gone
    // Now that the iPhone can reach this PC, the code and its QR are there.
    await page.locator('.pair-code').filter({ hasText: /^[A-Z0-9]{4}-[A-Z0-9]{4}$/ }).waitFor();
    await page.locator('.qr-tile:not(.is-off) img').waitFor();
    await page.getByRole('button', { name: 'Create an API key' }).click();
    const dlg = page.locator('.api-key-dialog');
    await dlg.waitFor();
    assert(await dlg.locator('input').inputValue() === 'API key', 'the key name should default to "API key"');
    await shot(page, P, 'api-key-name');
    await dlg.locator('input').fill('VS Code');
    await dlg.getByRole('button', { name: 'Create key' }).click();
    const secret = dlg.locator('.secret');
    await secret.waitFor();
    const token = (await secret.innerText()).trim();
    assert(/^[A-Za-z0-9_-]{32,}$/.test(token), `unexpected key "${token}"`);
    assert(/You won.t see this key again\. Anyone with it can use your AI\./.test(await dlg.innerText()), 'the one-time warning is missing');
    const here = await dlg.locator('.url-item[data-url="pc"] code').innerText();
    assert(here === `${base}/v1`, `base URL on this PC is "${here}"`);
    const there = await dlg.locator('.url-item[data-url="remote"] code').innerText();
    assert(there === 'https://jake-pc.tail1234.ts.net/v1', `base URL for other devices is "${there}"`);
    await page.mouse.move(0, 0);
    await shot(page, P, 'api-key');
    await dlg.getByRole('button', { name: 'Copy API key' }).click();
    await dlg.getByRole('button', { name: 'Copy API key' }).filter({ hasText: 'Copied' }).waitFor();
    assert(await page.evaluate(() => navigator.clipboard.readText()) === token, 'Copy did not copy the key');
    // The PC stays itself: making a key must not sign this browser in as the key.
    const cookies = await page.context().cookies();
    assert(!cookies.some((c) => c.name === 'oracle_token'), 'creating an API key set a sign-in cookie on the PC');
    const auth = await page.evaluate(() => fetch('/api/auth').then((r) => r.json()));
    assert(auth.local === true && !auth.device, `the PC is now signed in as a device: ${JSON.stringify(auth)}`);
    await dlg.getByRole('button', { name: 'Done' }).click();
    await dlg.waitFor({ state: 'detached' });
    assert(!(await page.content()).includes(token), 'the key is still on the page after closing the dialog');
    const keyRow = page.locator('.settings-page .device-row', { hasText: 'VS Code' });
    await keyRow.waitFor();
    assert(/Other app/.test(await keyRow.innerText()), 'the new key should be listed as "Other app"');
    await page.keyboard.press('Escape');
    await page.locator('.settings').waitFor({ state: 'detached' });
  });

  await step(page, P, 'collapse sidebar', async () => {
    await page.locator('.main').click({ position: { x: 600, y: 300 } });
    await page.keyboard.press('Control+b');
    await page.locator('.app.sidebar-collapsed').waitFor();
    await page.waitForTimeout(300);
    await shot(page, P, 'sidebar-collapsed');
    await page.keyboard.press('Control+b');
    await page.locator('.app:not(.sidebar-collapsed)').waitFor();
  });

  await step(page, P, 'connection banner', async () => {
    con.allow.push(/status of 503/); // the preview refuses /api/events while "dropped"
    await fetch(`${base}/__preview/drop-events?seconds=5`, { method: 'POST' });
    await page.locator('.banner:not([hidden])').waitFor({ timeout: 6000 });
    await shot(page, P, 'reconnecting');
    await page.locator('.banner').waitFor({ state: 'hidden', timeout: 20000 });
    con.allow.pop();
  });

  await step(page, P, 'no console errors', async () => {
    assert(con.errors.length === 0, `console errors: ${con.errors.join(' | ')}`);
  });
  await ctx.close();
}

// ---------------------------------------------------------------------------------------------
// Desktop: a paired device (another computer) sees no PC-only controls
// ---------------------------------------------------------------------------------------------

async function desktopPaired(browser, base) {
  const P = 'paired';
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  ctx.setDefaultTimeout(10000);
  const page = await ctx.newPage();
  const con = watchConsole(page, P);

  await step(page, P, 'pair as another device (?as=device)', async () => {
    await page.goto(`${base}/?as=device#pair=${PAIR_CODE}`);
    await composer(page).waitFor({ timeout: 10000 });
    const auth = await page.evaluate(() => fetch('/api/auth').then((r) => r.json()));
    assert(auth.local === false && auth.device, `expected a paired device, got ${JSON.stringify(auth)}`);
  });

  await step(page, P, 'settings hide PC-only controls', async () => {
    await openSettingsTab(page, 'general');
    assert(await page.getByRole('switch', { name: 'Start with Windows' }).count() === 0, '"Start with Windows" is shown on a paired device');
    await page.locator('.settings-page .pc-only-note', { hasText: 'You can change “Start with Windows” on the PC running Oracle.' }).waitFor();
    await page.getByRole('button', { name: 'Sign out' }).waitFor();
    await shot(page, P, 'settings-general');

    await openSettingsTab(page, 'models');
    await page.locator('.settings-page .row.is-clickable').first().waitFor();
    assert(await page.locator('.settings-page form.add-row').count() === 0, 'the add-folder field is shown on a paired device');
    assert(await page.locator('.settings-page [aria-label^="Remove C:"]').count() > 0, 'removing a model folder should still work');
    assert(/You can add folders on the PC running Oracle\./.test(await pageText(page)), 'missing the add-folders note');
    await shot(page, P, 'settings-models');

    await openSettingsTab(page, 'iphone');
    assert(await page.locator('.settings-page h1').first().innerText() === 'Devices', 'the tab should be called Devices');
    await page.locator('.settings-page .device-row').first().waitFor();
    assert(await page.locator('.pair-code, .qr-tile').count() === 0, 'a pairing code is shown on a paired device');
    assert(await page.getByRole('button', { name: 'Create an API key' }).count() === 0, '"Create an API key" is shown on a paired device');
    assert(await page.getByRole('switch', { name: 'Require pairing on this PC' }).count() === 0, '"Require pairing" is shown on a paired device');
    const menus = page.locator('.settings-page .device-row [aria-label^="Options for"]');
    assert(await menus.count() === 1, `only this device should have options, found ${await menus.count()}`);
    const own = page.locator('.settings-page .device-row', { hasText: 'This device' });
    assert(await own.locator('[aria-label^="Options for"]').count() === 1, 'the options button is not on this device\'s row');
    assert(/Other devices can be renamed or removed on the PC running Oracle\./.test(await pageText(page)), 'missing the other-devices note');
    await page.waitForTimeout(200);
    await shot(page, P, 'settings-devices');

    await openSettingsTab(page, 'remote');
    assert(await page.locator('.settings-page .segmented').count() === 0, 'the remote access switch is shown on a paired device');
    await page.locator('.settings-page .pc-only-note', { hasText: 'You can change this on the PC running Oracle.' }).waitFor();
    await page.locator('.settings-page .status-card').waitFor();
    // A paired device may change this one; it names the PC as seen from elsewhere.
    await page.getByRole('switch', { name: 'Keep the PC awake' }).waitFor();
    assert(!/this PC/i.test(await page.locator('.settings-page .group', { hasText: 'Keep the PC awake' }).locator('.group-label, .row-label').allInnerTexts().then((t) => t.join(' '))), '"this PC" on a device that is not the PC');
    await shot(page, P, 'settings-remote');

    await openSettingsTab(page, 'engine');
    await page.locator('.settings-page .pc-only-note', { hasText: 'You can install or update llama.cpp on the PC running Oracle.' }).waitFor();
    assert(await page.locator('.settings-page').getByText('Install or update', { exact: true }).count() === 0, 'install/update is shown on a paired device');
    assert(await page.getByRole('switch', { name: 'Check for updates' }).count() === 1, '"Check for updates" should still be there');
    await shot(page, P, 'settings-engine');
  });

  await step(page, P, 'rename this device', async () => {
    await openSettingsTab(page, 'iphone');
    const own = page.locator('.settings-page .device-row', { hasText: 'This device' });
    await own.locator('[aria-label^="Options for"]').click();
    await clickMenuItem(page, 'Rename');
    const input = page.locator('.dialog input');
    await input.fill('Work laptop');
    await page.locator('.dialog').getByRole('button', { name: 'Save' }).click();
    await page.locator('.settings-page .device-row', { hasText: 'Work laptop' }).waitFor();
  });

  await step(page, P, 'removing a folder still works', async () => {
    await openSettingsTab(page, 'models');
    const before = await page.locator('.settings-page [aria-label^="Remove C:"]').count();
    await page.locator('.settings-page [aria-label^="Remove C:"]').last().click();
    await page.waitForFunction((n) => document.querySelectorAll('.settings-page [aria-label^="Remove C:"]').length === n - 1, before);
    await page.keyboard.press('Escape');
    await page.locator('.settings').waitFor({ state: 'detached' });
  });

  await step(page, P, 'no console errors', async () => {
    assert(con.errors.length === 0, `console errors: ${con.errors.join(' | ')}`);
  });
  await ctx.close();
}

// ---------------------------------------------------------------------------------------------
// First run finished somewhere else (the tray, another tab): setup closes into the chat
// ---------------------------------------------------------------------------------------------

async function setupFinishedElsewhere(browser, base) {
  const P = 'desktop';
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  ctx.setDefaultTimeout(10000);
  const page = await ctx.newPage();
  const con = watchConsole(page, P);

  await step(page, P, 'setup closes when firstRun turns false', async () => {
    await page.goto(`${base}/`);
    await page.getByRole('button', { name: 'Get started' }).waitFor();
    await postJSON(base, '/__preview/finish-setup');
    await page.locator('.onboard').waitFor({ state: 'detached' });
    await composer(page).waitFor();
    await page.locator('.toast', { hasText: 'Oracle is set up and ready.' }).waitFor();
    await page.locator('.composer .model-btn', { hasText: 'Gemma 4 12B' }).waitFor();
    await shot(page, P, 'setup-finished-elsewhere');
  });

  await step(page, P, 'no console errors (setup elsewhere)', async () => {
    assert(con.errors.length === 0, `console errors: ${con.errors.join(' | ')}`);
  });
  await ctx.close();
}

async function pairedSetup(browser, base) {
  const P = 'paired';
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  ctx.setDefaultTimeout(10000);
  const page = await ctx.newPage();
  const con = watchConsole(page, P);

  await step(page, P, 'setup waits for the PC to install llama.cpp', async () => {
    await page.goto(`${base}/#pair=${PAIR_CODE}`);
    await page.getByRole('button', { name: 'Get started' }).click();
    await page.getByText('Waiting for llama.cpp to be installed on the PC…').waitFor();
    assert(await page.getByRole('button', { name: /Install llama\.cpp|Try again/ }).count() === 0, 'a paired device is offered the Install button');
    await page.waitForTimeout(300);
    await shot(page, P, 'onboarding-engine');
    await postJSON(base, '/__preview/finish-setup');
    await page.locator('.onboard').waitFor({ state: 'detached' });
    await composer(page).waitFor();
  });

  await step(page, P, 'no console errors (setup)', async () => {
    assert(con.errors.length === 0, `console errors: ${con.errors.join(' | ')}`);
  });
  await ctx.close();
}

// ---------------------------------------------------------------------------------------------
// Desktop: behaviour under slow answers, lost connections and a second device
// ---------------------------------------------------------------------------------------------

/** A 1x1 PNG. */
const DOT_PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64');

const getJSON = async (base, urlPath) => (await fetch(`${base}${urlPath}`)).json();
const previewHelper = async (base, what) => {
  const res = await fetch(`${base}/__preview/${what}`, { method: 'POST' });
  if (!res.ok) throw new Error(`/__preview/${what}: ${res.status}`);
};
/** Wait until fn() (async) returns something truthy; returns it. */
async function until(fn, what, timeout = 5000) {
  const end = Date.now() + timeout;
  for (;;) {
    const v = await fn();
    if (v) return v;
    if (Date.now() > end) throw new Error(`timed out waiting for ${what}`);
    await new Promise((r) => setTimeout(r, 100));
  }
}
const chatIdOf = (page) => (/#\/chat\/([^/?]+)/.exec(page.url()) || [])[1] || '';
const focusIs = (page, selector) => page.evaluate((sel) => !!document.activeElement && document.activeElement.matches(sel), selector);

const card0 = (page) => page.locator('.settings .card', { hasText: 'gpt-oss 20B' });

/** The size of the area that reacts to a tap on the first visible match (pseudo-element expanders count). */
function hitSize(page, selector) {
  return page.evaluate((sel) => {
    const el = [...document.querySelectorAll(sel)].find((e) => e.getBoundingClientRect().width > 0);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2;
    const cy = r.top + r.height / 2;
    const hits = (x, y) => { const t = document.elementFromPoint(x, y); return !!t && (t === el || el.contains(t)); };
    if (!hits(cx, cy)) return { w: 0, h: 0 };
    let [l, rr, t, b] = [cx, cx, cy, cy];
    while (hits(l - 1, cy)) l--;
    while (hits(rr + 1, cy)) rr++;
    while (hits(cx, t - 1)) t--;
    while (hits(cx, b + 1)) b++;
    return { w: rr - l + 1, h: b - t + 1 };
  }, selector);
}

async function desktopBehaviour(browser, base) {
  const P = 'desktop';
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  ctx.setDefaultTimeout(10000);
  const page = await ctx.newPage();
  const con = watchConsole(page, P);
  const newChat = async () => {
    await page.locator('.sidebar .nav-row').first().click();
    await page.locator('.main.is-empty').waitFor();
  };

  await step(page, P, 'Enter sends, Shift+Enter starts a new line', async () => {
    await page.goto(`${base}/`);
    await composer(page).waitFor();
    await composer(page).click();
    await page.keyboard.type('Line one');
    await page.keyboard.press('Shift+Enter');
    await page.keyboard.type('hello there');
    assert(await composer(page).inputValue() === 'Line one\nhello there', 'Shift+Enter did not start a new line');
    assert(!/#\/chat\//.test(page.url()), 'Shift+Enter sent the message');
    await page.keyboard.press('Enter');
    await page.waitForURL(/#\/chat\//);
    await page.locator('.msg-user .bubble', { hasText: 'Line one' }).waitFor();
    await waitReplyDone(page);
    assert(await composer(page).inputValue() === '', 'the message box was not emptied after sending');
  });

  await step(page, P, 'message box is one line high after the first message', async () => {
    const height = () => composer(page).evaluate((el) => el.getBoundingClientRect().height);
    const before = await height();
    await composer(page).click();
    await page.keyboard.type('x');
    const after = await height();
    await page.keyboard.press('Backspace');
    assert(Math.abs(before - after) < 1, `the message box changed height on the first key press (${before} -> ${after})`);
    assert(before < 60, `the message box kept its tall new-chat height (${before}px)`);
  });

  await step(page, P, 'Retry writes the reply again', async () => {
    const count = await page.locator('.msg-assistant').count();
    const first = await lastAssistant(page).getAttribute('data-id');
    await lastAssistant(page).hover();
    await lastAssistant(page).getByRole('button', { name: 'Retry' }).click();
    await page.waitForFunction((id) => {
      const m = [...document.querySelectorAll('.msg-assistant')].pop();
      return m && m.dataset.id && m.dataset.id !== id;
    }, first);
    await waitReplyDone(page);
    assert(await page.locator('.msg-assistant').count() === count, 'Retry added a reply instead of replacing the last one');
    assert((await lastAssistant(page).locator('.msg-body').innerText()).length > 10, 'the new reply is empty');
  });

  await step(page, P, 'attach a picture; it comes back when sending fails', async () => {
    await page.locator('.composer input[type="file"]').setInputFiles({ name: 'dot.png', mimeType: 'image/png', buffer: DOT_PNG });
    await page.locator('.attachment img').waitFor();
    await composer(page).fill('hello, what is in this picture?');
    con.allow.push(/status of 500/);
    await page.route('**/api/chats/*/send', (route) => route.fulfill({
      status: 500, contentType: 'application/json', body: JSON.stringify({ error: 'Oracle couldn’t send that just now.' }),
    }), { times: 1 });
    await page.locator('.send-btn').click();
    await page.locator('.toast.error', { hasText: 'couldn’t send that' }).waitFor();
    assert(await composer(page).inputValue() === 'hello, what is in this picture?', 'the text did not come back after the failed send');
    assert(await page.locator('.attachment img').count() === 1, 'the picture did not come back after the failed send');
    con.allow.pop();
    await page.locator('.send-btn').click();
    await page.locator('.msg-user .msg-images img').last().waitFor();
    await waitReplyDone(page);
    assert(await page.locator('.attachment').count() === 0, 'the picture is still in the message box after sending');
    const chat = await getJSON(base, `/api/chats/${chatIdOf(page)}`);
    const sent = chat.messages.filter((m) => m.role === 'user').pop();
    assert(sent.images?.length === 1 && sent.images[0].startsWith('data:image/'), 'the PC did not receive the picture');
  });

  await step(page, P, 'Stop pressed while the message is still being sent', async () => {
    await previewHelper(base, 'delay?what=send&seconds=1.5');
    await sendMessage(page, 'Give me a long answer about trees');
    await page.locator('.send-btn.is-stop').waitFor({ timeout: 1000 }); // Stop is there before the PC answered
    await page.locator('.send-btn.is-stop').click();
    await previewHelper(base, 'delay?what=send&seconds=0');
    await lastAssistant(page).locator('.msg-stopped').waitFor({ timeout: 6000 });
    await page.waitForFunction(() => !document.querySelector('.send-btn.is-stop'));
    const chat = await getJSON(base, `/api/chats/${chatIdOf(page)}`);
    assert(chat.generating === false, 'the PC is still writing the reply that was stopped');
  });

  await step(page, P, 'first message shows at once while the chat is being created; a second one waits', async () => {
    await newChat();
    const before = (await getJSON(base, '/api/chats')).length;
    await previewHelper(base, 'delay?what=create&seconds=1.2');
    await composer(page).fill('First hello');
    await page.keyboard.press('Enter');
    await page.locator('.msg-user .bubble', { hasText: 'First hello' }).waitFor({ timeout: 800 });
    await composer(page).fill('Second hello');
    await page.keyboard.press('Enter');
    await previewHelper(base, 'delay?what=create&seconds=0');
    await page.waitForURL(/#\/chat\//);
    await waitReplyDone(page);
    const after = await getJSON(base, '/api/chats');
    assert(after.length === before + 1, `one message made ${after.length - before} chats`);
    assert(await composer(page).inputValue() === 'Second hello', 'the second message was lost instead of waiting in the message box');
    assert(await page.locator('.msg-user').count() === 1, 'the second message was sent while the first was still being sent');
    await composer(page).fill('');
  });

  await step(page, P, 'a message sent while a chat is opening goes into that chat', async () => {
    const chats = await getJSON(base, '/api/chats');
    const target = chats.find((c) => /transformers/.test(c.title));
    await previewHelper(base, 'delay?what=chat&seconds=1.2');
    await page.locator('.chat-link', { hasText: 'Explain how transformers work' }).click();
    await page.locator('.thread-loading').waitFor(); // the chat is on its way, nothing of it is here yet
    await composer(page).fill('hello again, tell me more');
    await page.keyboard.press('Enter');
    assert(await page.locator('.thread-loading').count() === 1, 'the chat had already arrived: nothing was tested');
    await previewHelper(base, 'delay?what=chat&seconds=0');
    await page.locator('.msg-user .bubble', { hasText: 'hello again, tell me more' }).waitFor();
    await until(async () => (await getJSON(base, `/api/chats/${target.id}`)).messages.some((m) => m.content === 'hello again, tell me more'),
      'the message to reach the chat that was opening');
    await until(async () => !(await getJSON(base, `/api/chats/${target.id}`)).generating, 'the reply', 10000);
    await waitReplyDone(page);
    assert(chatIdOf(page) === target.id, 'the message went into another chat');
    assert((await getJSON(base, '/api/chats')).length === chats.length, 'a new chat was made for a message typed into an open one');
    assert(/running privately/.test(await lastAssistant(page).innerText()), 'the reply is not shown');
  });

  await step(page, P, 'double-click to rename while the PC answers slowly', async () => {
    await previewHelper(base, 'delay?what=chat&seconds=0.8');
    await page.locator('.chat-link', { hasText: 'Fix the bug in my Python script' }).dblclick();
    await page.locator('.chat-rename').waitFor();
    await page.waitForTimeout(1400); // the chat it also opened has arrived by now
    await previewHelper(base, 'delay?what=chat&seconds=0');
    assert(await focusIs(page, '.chat-rename'), 'the name field lost the keyboard when the chat finished opening');
    await page.keyboard.type('Bug hunt');
    await page.keyboard.press('Enter');
    await page.locator('.chat-row', { hasText: 'Bug hunt' }).waitFor();
    assert(await composer(page).inputValue() === '', 'the new name was typed into the message box');
    assert(await focusIs(page, '.chat-row[data-id] .chat-link'), 'after Enter the keyboard is not on the renamed chat');
  });

  await step(page, P, 'a name being typed survives a refresh of the chat list', async () => {
    await page.locator('.chat-link', { hasText: 'Notes from the book club' }).dblclick();
    const input = page.locator('.chat-rename');
    await input.waitFor();
    await page.waitForFunction(() => document.activeElement?.classList.contains('chat-rename'));
    await page.keyboard.type('Half typed');
    // Meanwhile another device starts a chat, and this page hears about it.
    const made = await postJSON(base, '/api/chats', {});
    await postJSON(base, `/api/chats/${made.id}/send`, { content: 'hello from the phone' });
    await page.waitForTimeout(2100);
    const listed = page.waitForResponse((r) => new URL(r.url()).pathname === '/api/chats' && r.request().method() === 'GET');
    await page.evaluate(() => window.dispatchEvent(new Event('online')));
    await listed;
    await page.waitForTimeout(300);
    assert(await input.count() === 1 && await input.inputValue() === 'Half typed', 'the half-typed name was thrown away by the refresh');
    assert(await focusIs(page, '.chat-rename'), 'the name field lost the keyboard');
    await page.keyboard.press('Enter');
    await page.locator('.chat-row', { hasText: 'Half typed' }).waitFor();
    await page.locator('.chat-row', { hasText: 'hello from the phone' }).waitFor(); // the postponed refresh happened
  });

  await step(page, P, 'an open chat shows what another device wrote', async () => {
    const id = chatIdOf(page);
    assert(id, 'no chat is open');
    await page.locator('.msg').first().waitFor();
    await page.waitForTimeout(2100);
    await postJSON(base, `/api/chats/${id}/send`, { content: 'hello, written on my phone' });
    await page.evaluate(() => window.dispatchEvent(new Event('focus'))); // the owner comes back to this window
    await page.locator('.msg-user .bubble', { hasText: 'hello, written on my phone' }).waitFor({ timeout: 5000 });
    await waitReplyDone(page);
    assert(/running privately/.test(await lastAssistant(page).innerText()), 'the reply to the other device\'s message is not shown');
  });

  await step(page, P, 'Ctrl+Shift+O in Settings starts a new chat', async () => {
    assert(chatIdOf(page), 'no chat is open');
    await page.keyboard.press('Control+,');
    await page.locator('.settings').waitFor();
    await page.keyboard.press('Control+Shift+O');
    await page.locator('.settings').waitFor({ state: 'detached' });
    await page.locator('.main.is-empty').waitFor();
    await page.waitForTimeout(500);
    assert(/#\/new$/.test(page.url()), `ended up on ${page.url()} instead of a new chat`);
    assert(await page.locator('.main.is-empty').count() === 1, 'the old chat came back');
    assert(await focusIs(page, '.composer-input'), 'the message box does not have the keyboard');
  });

  await step(page, P, 'new-chat screen keeps still while a model loads', async () => {
    await page.goto(`${base}/#/new`);
    await page.locator('.main.is-empty .chip').first().waitFor();
    await page.waitForTimeout(700); // greeting decode
    const tops = () => page.evaluate(() => ['.hero', '.composer', '.chip'].map((s) => Math.round(document.querySelector(s).getBoundingClientRect().top * 10) / 10));
    const idle = await tops();
    await postJSON(base, '/api/models/select', { id: 'llama-3.3-8b-instruct-Q8_0' });
    await page.locator('.composer-status', { hasText: /Loading/ }).waitFor({ timeout: 3000 });
    const loading = await tops();
    assert(String(loading) === String(idle), `the screen moved when loading started: ${idle} -> ${loading}`);
    await shot(page, P, 'new-chat-model-loading');
    await page.locator('.composer .model-btn', { hasText: 'Llama 3.3 8B' }).waitFor({ timeout: 8000 });
    await page.waitForFunction(() => !document.querySelector('.composer-status')?.textContent, null, { timeout: 8000 });
    const done = await tops();
    assert(String(done) === String(idle), `the screen moved when loading ended: ${idle} -> ${done}`);
    await postJSON(base, '/api/models/select', { id: 'gemma-4-12b-it-Q4_K_M' });
    await page.locator('.composer .model-btn', { hasText: 'Gemma 4 12B' }).waitFor({ timeout: 8000 });
    await until(async () => (await getJSON(base, '/api/status')).model.state === 'loaded', 'the model to load', 8000);
  });

  await step(page, P, 'Undo for a deleted chat with the keyboard', async () => {
    const row = page.locator('.chat-row', { hasText: 'Half typed' });
    await row.locator('.chat-more').focus();
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => document.activeElement?.getAttribute('role') === 'menuitem');
    await page.keyboard.press('End');
    assert(await page.evaluate(() => document.activeElement.textContent.trim()) === 'Delete', 'End did not reach Delete in the menu');
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => document.activeElement?.closest('[role="alertdialog"]') && document.activeElement.textContent.trim() === 'Cancel');
    await page.keyboard.press('Tab'); // from Cancel to Delete
    assert(await page.evaluate(() => document.activeElement.textContent.trim()) === 'Delete', 'Tab did not reach Delete in the dialog');
    await page.keyboard.press('Enter');
    await row.waitFor({ state: 'detached' });
    await page.waitForFunction(() => document.activeElement?.classList.contains('toast-action'), null, { timeout: 2000 });
    await page.waitForTimeout(5500); // time to read the message and decide
    assert(await focusIs(page, '.toast-action'), 'Undo was gone after five seconds');
    await page.keyboard.press('Enter');
    await row.waitFor();
    await page.waitForTimeout(600);
    assert((await getJSON(base, '/api/chats')).some((c) => c.title === 'Half typed'), 'the chat was deleted although Undo was pressed');
    assert(await page.evaluate(() => document.activeElement !== document.body), 'the keyboard was left nowhere after Undo');
  });

  await step(page, P, 'settings tabs for keyboard and screen reader', async () => {
    await openSettingsTab(page, 'general');
    const info = await page.evaluate(() => {
      const list = document.querySelector('.settings [role="tablist"]');
      const tabs = [...list.querySelectorAll('[role="tab"]')];
      const panel = document.querySelector('.settings [role="tabpanel"]');
      const selected = tabs.find((t) => t.getAttribute('aria-selected') === 'true');
      return {
        onlyTabs: [...list.children].every((c) => c.getAttribute('role') === 'tab'),
        named: !!(list.getAttribute('aria-label') || document.getElementById(list.getAttribute('aria-labelledby') || '')),
        controls: tabs.every((t) => t.getAttribute('aria-controls') === panel.id),
        labelled: panel.getAttribute('aria-labelledby') === selected?.id,
        tabStops: tabs.filter((t) => t.tabIndex === 0).length,
        scroll: [panel.scrollHeight, panel.clientHeight],
      };
    });
    assert(info.onlyTabs, 'the tab list holds something that is not a tab');
    assert(info.named && info.controls && info.labelled, `tabs and page are not linked: ${JSON.stringify(info)}`);
    assert(info.tabStops === 1, `${info.tabStops} tabs are in the Tab order instead of one`);
    assert(info.scroll[0] === info.scroll[1], `General scrolls although it fits (${info.scroll[0]} of ${info.scroll[1]})`);
    await page.locator('.settings-tab[data-tab="general"]').focus();
    await page.keyboard.press('ArrowDown');
    assert(await focusIs(page, '.settings-tab[data-tab="models"]'), 'Arrow Down does not move to the next tab');
    await page.keyboard.press('End');
    assert(await focusIs(page, '.settings-tab[data-tab="about"]'), 'End does not move to the last tab');
  });

  await step(page, P, 'a changed setting is saved, also after Oracle restarted', async () => {
    await openSettingsTab(page, 'general');
    const stale = [];
    const watch = (r) => { if (r.status() === 409) stale.push(r.url()); };
    page.on('response', watch);
    const sw = page.getByRole('switch', { name: 'Open chat at startup' });
    assert(await sw.getAttribute('aria-checked') === 'true', 'unexpected start value');
    await sw.click();
    await page.waitForFunction(() => fetch('/api/settings').then((r) => r.json()).then((s) => s.openChatOnStartup === false));
    await page.reload();
    await page.locator('.settings').waitFor();
    assert(await page.getByRole('switch', { name: 'Open chat at startup' }).getAttribute('aria-checked') === 'false', 'the change was gone after a reload');
    // Oracle restarts while this page stays open: it no longer knows the settings this page loaded.
    // (a) The page notices the break and loads them again by itself.
    con.allow.push(/status of 503/);
    await previewHelper(base, 'restart');
    const reloaded = page.waitForResponse((r) => new URL(r.url()).pathname === '/api/settings' && r.request().method() === 'GET', { timeout: 15000 });
    await previewHelper(base, 'drop-events?seconds=1');
    await reloaded;
    await page.locator('.banner').waitFor({ state: 'hidden', timeout: 15000 });
    con.allow.pop();
    await page.waitForTimeout(300);
    await page.getByRole('switch', { name: 'Background animation' }).click();
    await page.waitForFunction(() => fetch('/api/settings').then((r) => r.json()).then((s) => s.digitalRain === false));
    assert(stale.length === 0, 'after reconnecting the page still sent settings the PC no longer knew');
    // (b) A restart the page did not notice: the change is made to the settings as they are now.
    con.allow.push(/status of 409/);
    await previewHelper(base, 'restart');
    await page.getByRole('switch', { name: 'Open chat at startup' }).click();
    await page.waitForFunction(() => fetch('/api/settings').then((r) => r.json()).then((s) => s.openChatOnStartup === true), null, { timeout: 5000 });
    con.allow.pop();
    page.off('response', watch);
    assert(await page.locator('.toast.error').count() === 0, `an error was shown: ${await page.locator('.toast.error').allInnerTexts()}`);
    assert(await page.getByRole('switch', { name: 'Open chat at startup' }).getAttribute('aria-checked') === 'true', 'the switch went back');
    const saved = await getJSON(base, '/api/settings');
    assert(saved.digitalRain === false && saved.openChatOnStartup === true, 'the settings on the PC are not what the page shows');
  });

  await step(page, P, 'Classic Llama Chat opens the address the PC gives', async () => {
    await page.route('**/api/engine', async (route) => {
      const res = await route.fetch();
      const body = await res.json();
      await route.fulfill({ response: res, json: { ...body, classicUrl: 'http://127.0.0.1:9123/' } });
    });
    await openSettingsTab(page, 'engine');
    const link = page.locator('.settings-page .row', { hasText: 'llama.cpp’s own chat page' }).getByRole('link', { name: 'Open' });
    await link.waitFor();
    assert(await link.getAttribute('href') === 'http://127.0.0.1:9123/', `Classic Llama Chat opens ${await link.getAttribute('href')}`);
    await page.unroute('**/api/engine');
  });

  await step(page, P, 'closing a model page with unsaved changes asks first', async () => {
    await openSettingsTab(page, 'models');
    await page.locator('.settings-page .row.is-clickable').first().click();
    await page.waitForURL(/#\/settings\/models\/model:/);
    const id = decodeURIComponent(/model:(.+)$/.exec(page.url())[1]);
    const prompt = page.getByRole('textbox', { name: 'System prompt' });
    await prompt.fill('Answer in one sentence.');
    await page.keyboard.press('Escape');
    const ask = page.locator('.dialog', { hasText: 'Save your changes?' });
    await ask.waitFor();
    await shot(page, P, 'settings-unsaved');
    await ask.getByRole('button', { name: 'Cancel' }).click();
    await ask.waitFor({ state: 'detached' });
    assert(await prompt.inputValue() === 'Answer in one sentence.', 'Cancel did not keep the page as it was');
    // The browser's Back (a swipe on the iPhone) asks too, and Cancel keeps the page and its address.
    const address = page.url();
    await page.goBack();
    await ask.waitFor();
    await ask.getByRole('button', { name: 'Cancel' }).click();
    await ask.waitFor({ state: 'detached' });
    assert(page.url() === address, `Back and Cancel left the address at ${page.url()}`);
    assert(await page.locator('.settings').count() === 1 && await prompt.inputValue() === 'Answer in one sentence.', 'Back dropped the unsaved changes');
    await page.locator('.settings-close').click(); // the X asks too
    await ask.waitFor();
    await ask.getByRole('button', { name: 'Discard' }).click();
    await page.locator('.settings').waitFor({ state: 'detached' });
    const model = () => getJSON(base, '/api/models').then((m) => m.models.find((x) => x.id === id));
    assert(!(await model()).settings?.systemPrompt, 'Discard saved the change');
    await openSettingsTab(page, 'models');
    await page.locator(`.settings-page .row.is-clickable[data-model="${id}"]`).click();
    await page.waitForURL(/#\/settings\/models\/model:/);
    await page.getByRole('textbox', { name: 'System prompt' }).fill('Answer in one sentence.');
    await page.keyboard.press('Escape');
    await ask.waitFor();
    await ask.getByRole('button', { name: 'Save' }).click();
    await page.locator('.settings').waitFor({ state: 'detached' });
    assert((await model()).settings?.systemPrompt === 'Answer in one sentence.', 'Save did not save the change');
    await until(async () => ['loaded', 'unloaded'].includes((await getJSON(base, '/api/status')).model.state), 'the model to reload', 8000);
  });

  await step(page, P, 'typing a folder while the Models page updates', async () => {
    await openSettingsTab(page, 'models');
    const field = page.locator('.settings-page form.add-row input[aria-label="Folder path"]');
    await field.click();
    await page.keyboard.type('D:\\My models');
    await postJSON(base, '/api/models/download', { id: 'unsloth/Phi-5-mini-GGUF:Q4_K_M' }); // status updates, then a new model
    await page.waitForTimeout(1500);
    assert(await field.inputValue() === 'D:\\My models', 'the folder being typed was erased');
    assert(await focusIs(page, 'input[aria-label="Folder path"]'), 'the folder field lost the keyboard');
    await page.keyboard.type(' 2');
    assert(await field.inputValue() === 'D:\\My models 2', 'typing went somewhere else');
    await postJSON(base, '/api/models/download/cancel', { id: 'unsloth/Phi-5-mini-GGUF:Q4_K_M' });
    await field.fill('');
  });

  await step(page, P, 'a download: progress in place, why it stopped, continue, delete', async () => {
    await page.locator('.settings-page .segmented [data-value="download"]').click();
    const card = page.locator('.card', { hasText: 'gpt-oss 20B' });
    // Started with the keyboard: focus stays in the card (on Cancel, where Download was).
    await card.getByRole('button', { name: 'Download', exact: true }).focus();
    await page.keyboard.press('Enter');
    const bar = card.getByRole('progressbar');
    await bar.waitFor();
    assert(await focusIs(page, '.card .dl-slot button'), 'the keyboard was dropped when the download started');
    assert(/gpt-oss 20B/.test(await bar.getAttribute('aria-label') || ''), 'the progress bar has no name');
    // The Cancel button is one and the same element while the numbers change (a click always lands).
    const cancel = await card.getByRole('button', { name: /Cancel download/ }).elementHandle();
    const text0 = await card.locator('.card-progress-text').innerText();
    await cancel.focus();
    await page.waitForFunction(([el, t]) => el.closest('.card').querySelector('.card-progress-text').innerText !== t, [cancel, text0]);
    assert(await cancel.evaluate((el) => el.isConnected && document.activeElement === el), 'Cancel was replaced during progress (a click would miss, focus is lost)');
    await shot(page, P, 'settings-download-running');
    // The connection to Hugging Face drops.
    await previewHelper(base, 'fail-downloads');
    await card.locator('.dl-note', { hasText: 'The download stopped' }).waitFor();
    assert(await focusIs(page, '.card button'), 'the keyboard was dropped when the download stopped');
    // The card says why; a message on top of it would only repeat that.
    await page.waitForTimeout(300);
    assert(await page.locator('.toast', { hasText: 'wasn’t downloaded' }).count() === 0, 'a toast repeats what the card on screen says');
    await page.mouse.move(700, 120);
    await shot(page, P, 'settings-download-failed');
    await card.getByRole('button', { name: 'Continue download' }).click();
    await bar.waitFor();
    assert(Number(await bar.getAttribute('aria-valuenow')) > 0, 'Continue started again from zero');
    await previewHelper(base, 'fail-downloads');
    const remove = card.getByRole('button', { name: /Delete partial files/ });
    await remove.focus();
    await page.keyboard.press('Enter');
    await card.getByRole('button', { name: 'Download', exact: true }).waitFor();
    assert(await focusIs(page, '.card .dl-slot button'), 'the keyboard was dropped when the partial files were deleted');
    assert(await card.locator('.dl-note').isHidden(), 'the reason is still shown after deleting the partial files');
    assert((await getJSON(base, '/api/status')).downloads.length === 0, 'the PC still lists the download');
  });

  await step(page, P, 'a download that stops while Settings is closed: a short message that leads to it', async () => {
    await card0(page).getByRole('button', { name: 'Download', exact: true }).click();
    await card0(page).getByRole('progressbar').waitFor();
    await page.keyboard.press('Escape');
    await page.locator('.settings').waitFor({ state: 'detached' });
    await previewHelper(base, 'fail-downloads');
    const toast = page.locator('.toast.error', { hasText: 'gpt-oss 20B wasn’t downloaded.' });
    await toast.waitFor();
    await page.waitForTimeout(250);
    const box = await toast.boundingBox();
    assert(box.width <= 520.5 && box.height <= 40.5, `the message is ${Math.round(box.width)}x${Math.round(box.height)} px`);
    await shot(page, P, 'download-stopped-toast');
    await toast.getByRole('button', { name: 'Show' }).click();
    await page.waitForURL(/#\/settings\/models\/download/);
    await card0(page).locator('.dl-note', { hasText: 'The download stopped' }).waitFor();
    await card0(page).getByRole('button', { name: /Delete partial files/ }).click();
    await card0(page).getByRole('button', { name: 'Download', exact: true }).waitFor();
    // A long message from the PC wraps instead of stretching across the window.
    const wide = await page.evaluate(async () => {
      const { toast: show } = await import('/assets/ui/toasts.js');
      const el = show('llama.cpp needs to be running to download models. Install it first, then try again from Settings → Models → Download.', { kind: 'error' });
      const r = el.getBoundingClientRect();
      el._dismiss();
      return { width: r.width, lines: Math.round(el.querySelector('.toast-text').getBoundingClientRect().height / 20) };
    });
    assert(wide.width <= 520.5 && wide.lines >= 2, `a long message is ${Math.round(wide.width)} px wide on ${wide.lines} line(s)`);
  });

  await step(page, P, 'a download started by name shows its progress', async () => {
    await page.getByRole('button', { name: 'Advanced: download by name' }).click();
    const field = page.locator('#dl-by-name input');
    await field.fill('someone/broken-model-GGUF:Q4_K_M');
    await field.press('Enter');
    const row = page.locator('.dl-row', { hasText: 'broken model' });
    await row.getByRole('progressbar').waitFor();
    // The preview stops this one a quarter of the way.
    await row.locator('.dl-note', { hasText: 'The download stopped' }).waitFor({ timeout: 8000 });
    await page.mouse.move(700, 120);
    await shot(page, P, 'settings-download-by-name-failed');
    await row.getByRole('button', { name: 'Continue download' }).click();
    await row.getByRole('progressbar').waitFor();
    await row.waitFor({ state: 'detached', timeout: 15000 }); // finished: it is a model on this PC now
    await page.locator('.settings-page .segmented [data-value="installed"]').click();
    await page.locator('.settings-page .row', { hasText: 'broken model' }).first().waitFor();
    await page.keyboard.press('Escape');
    await page.locator('.settings').waitFor({ state: 'detached' });
  });

  await step(page, P, 'a reply of thousands of ">" still opens', async () => {
    await page.goto(`${base}/#/new`);
    await page.locator('.main.is-empty').waitFor();
    await sendMessage(page, 'Write me a nested quote please');
    await page.waitForURL(/#\/chat\//);
    await waitReplyDone(page);
    await lastAssistant(page).locator('.md blockquote').first().waitFor();
    assert(/That was a lot of quoting/.test(await lastAssistant(page).innerText()), 'the rest of the reply is missing');
    await page.reload();
    await page.locator('.msg-assistant .md blockquote').first().waitFor();
    assert(await page.locator('.thread-error').count() === 0, 'the chat could not be opened');
    const depth = await page.locator('.msg-assistant .md blockquote').count();
    assert(depth > 0 && depth <= 32, `${depth} quote levels were built`);
  });

  await step(page, P, 'a reply cut off by a full context says so', async () => {
    await page.goto(`${base}/#/new`);
    await page.locator('.main.is-empty').waitFor();
    await sendMessage(page, 'This one will be cut off');
    await page.waitForURL(/#\/chat\//);
    await waitReplyDone(page);
    const note = lastAssistant(page).locator('.msg-cutoff');
    await note.waitFor();
    assert(/cut off because the chat reached the model’s context size/.test(await note.innerText()), `the note says: ${await note.innerText()}`);
    assert(await note.getAttribute('role') === null, 'a cut-off reply is announced like an error');
    assert(await lastAssistant(page).locator('.msg-notice').count() === 0, 'a cut-off reply is shown as a failed one');
    assert(/largest piece of/.test(await lastAssistant(page).locator('.msg-body').innerText()), 'the text written so far is missing');
    await page.mouse.move(700, 80);
    await shot(page, P, 'reply-cut-off');
    await page.reload(); // the PC keeps the mark: it is still there when the chat is opened again
    await page.locator('.msg-assistant .msg-cutoff').waitFor();
    // An ordinary reply has no such note.
    await sendMessage(page, 'hello');
    await waitReplyDone(page);
    assert(await lastAssistant(page).locator('.msg-cutoff').count() === 0, 'an ordinary reply got the cut-off note');
    assert(await page.locator('.msg-assistant .msg-cutoff').count() === 1, 'the earlier note is gone');
  });

  await step(page, P, 'Keep this PC awake is a switch under Remote access', async () => {
    await openSettingsTab(page, 'remote');
    const sw = page.getByRole('switch', { name: 'Keep this PC awake' });
    await sw.waitFor();
    assert(await sw.getAttribute('aria-checked') === 'true', 'it should be on unless the owner turns it off');
    await sw.click();
    await page.waitForFunction(() => fetch('/api/settings').then((r) => r.json()).then((s) => s.keepAwake === false));
    await page.reload();
    await page.locator('.settings').waitFor();
    assert(await page.getByRole('switch', { name: 'Keep this PC awake' }).getAttribute('aria-checked') === 'false', 'the change was gone after a reload');
    await page.getByRole('switch', { name: 'Keep this PC awake' }).click();
    await page.waitForFunction(() => fetch('/api/settings').then((r) => r.json()).then((s) => s.keepAwake === true));
    // The log page says what a log can give away, next to the button that copies it.
    await openSettingsTab(page, 'logs');
    assert(/Windows user name/.test(await page.locator('.settings-page .logs-note').innerText()), 'no note about what the log contains');
    await page.keyboard.press('Escape');
    await page.locator('.settings').waitFor({ state: 'detached' });
  });

  await step(page, P, 'no console errors (behaviour)', async () => {
    assert(con.errors.length === 0, `console errors: ${con.errors.join(' | ')}`);
  });
  await page.close();

  // A reply whose connection goes silent without closing. The page's clock is driven by the test so
  // the 50 seconds it waits before reconnecting take no time here.
  const page2 = await ctx.newPage();
  const con2 = watchConsole(page2, P);
  await step(page2, P, 'a reply whose connection stalls picks up again', async () => {
    await page2.clock.install();
    await page2.goto(`${base}/`);
    await composer(page2).waitFor();
    await sendMessage(page2, 'Give me a long answer about rivers');
    await page2.waitForURL(/#\/chat\//);
    const length = () => lastAssistant(page2).locator('.msg-body').innerText().then((t) => t.length);
    await page2.waitForFunction(() => ([...document.querySelectorAll('.msg-assistant .msg-body')].pop()?.innerText.length || 0) > 80);
    await previewHelper(base, 'stall-streams');
    await page2.waitForTimeout(500);
    const stuck = await length();
    await page2.waitForTimeout(1200);
    assert(await length() === stuck, 'the preview did not stall the reply');
    con2.allow.push(/status of 503|Failed to load resource/);
    await page2.clock.fastForward(51000); // nothing arrived for 50 s, not even a ping
    await page2.waitForFunction((n) => ([...document.querySelectorAll('.msg-assistant .msg-body')].pop()?.innerText.length || 0) > n + 40, stuck, { timeout: 8000 });
    await page2.locator('.send-btn.is-stop').click(); // and Stop works
    await lastAssistant(page2).locator('.msg-stopped').waitFor({ timeout: 6000 });
    await page2.waitForFunction(() => !document.querySelector('.send-btn.is-stop'));
    con2.allow.pop();
    assert(con2.errors.length === 0, `console errors: ${con2.errors.join(' | ')}`);
  });
  await ctx.close();
}

// ---------------------------------------------------------------------------------------------
// First run: what can go wrong, and the phone
// ---------------------------------------------------------------------------------------------

async function setupProblems(browser, base) {
  const P = 'desktop';
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  ctx.setDefaultTimeout(10000);
  const page = await ctx.newPage();
  const con = watchConsole(page, P);

  await step(page, P, 'setup: a failed install can be looked into and tried again', async () => {
    await previewHelper(base, 'engine-problem?kind=install');
    await page.goto(`${base}/`);
    await page.getByRole('button', { name: 'Get started' }).click();
    await page.getByRole('button', { name: 'Install llama.cpp' }).click();
    const problem = page.locator('.install-problem');
    await problem.waitFor({ timeout: 15000 });
    assert(/Installing llama\.cpp failed/.test(await problem.innerText()), 'the reason is not shown');
    assert(!/Settings → Logs/.test(await problem.innerText()), 'setup points to Settings, which cannot be opened here');
    await page.mouse.move(100, 500);
    await shot(page, P, 'onboarding-2-install-failed');
    await problem.getByRole('button', { name: 'Show details' }).click();
    const logs = page.locator('.logs-dialog');
    await logs.waitFor();
    await page.waitForFunction(() => (document.querySelector('.logs-dialog .logs-box')?.textContent || '').length > 50);
    await shot(page, P, 'onboarding-logs');
    await page.keyboard.press('Escape');
    await logs.waitFor({ state: 'detached' });
    await page.getByRole('button', { name: 'Try again' }).waitFor();
  });

  await step(page, P, 'setup: the missing Visual C++ runtime comes with a link to it', async () => {
    await previewHelper(base, 'engine-problem?kind=vc');
    await page.getByRole('button', { name: 'Try again' }).click();
    const link = page.locator('.install-problem a', { hasText: 'Download it from Microsoft' });
    await link.waitFor({ timeout: 15000 });
    assert(/^https:\/\/aka\.ms\/.*vc_redist/.test(await link.getAttribute('href')), `the link goes to ${await link.getAttribute('href')}`);
    assert(await link.getAttribute('target') === '_blank', 'the link would replace the setup page');
    const text = await page.locator('.install-problem').innerText();
    assert(/Visual C\+\+ Redistributable/.test(text) && !/https?:\/\//.test(text), `the message still spells out the address: ${text}`);
    await page.mouse.move(100, 500);
    await shot(page, P, 'onboarding-2-vc-missing');
  });

  await step(page, P, 'setup: llama.cpp that is installed but did not start can be started again', async () => {
    // Nothing further on works without it, so the way forward is "Try again", not Continue.
    const again = page.getByRole('button', { name: 'Try again' });
    await again.waitFor();
    assert(await page.getByRole('button', { name: 'Continue' }).count() === 0, 'Continue is offered while llama.cpp cannot start');
    const top = () => page.locator('.onboard-actions .btn-primary').evaluate((b) => Math.round(b.getBoundingClientRect().top));
    const top0 = await top();
    // Nothing was put right yet: it says it is starting, then shows the reason again.
    await again.focus();
    await page.keyboard.press('Enter');
    await page.locator('.onboard-actions .btn-primary[aria-disabled="true"]', { hasText: 'Starting' }).waitFor();
    assert(await page.locator('.install-problem').count() === 0, 'the old problem is still shown while llama.cpp starts');
    await again.waitFor();
    await page.locator('.install-problem', { hasText: 'Visual C++ Redistributable' }).waitFor();
    assert(await focusIs(page, '.onboard-actions .btn-primary'), 'the keyboard was dropped when the start failed again');
    // The owner installed the runtime.
    await previewHelper(base, 'engine-problem?kind=fixed');
    await page.keyboard.press('Enter');
    const cont = page.getByRole('button', { name: 'Continue' });
    await cont.waitFor();
    assert(await page.locator('.onboard h1').innerText() === 'The AI engine is ready', 'the title does not say it is ready');
    assert(await page.locator('.install-problem').count() === 0, 'the problem is still shown after llama.cpp started');
    assert(await focusIs(page, '.onboard-actions .btn-primary') && await top() === top0, 'the button moved or lost the keyboard when llama.cpp started');
    await cont.click();
    await page.locator('.choice').first().waitFor();
  });

  await step(page, P, 'no console errors (setup problems)', async () => {
    assert(con.errors.length === 0, `console errors: ${con.errors.join(' | ')}`);
  });
  await ctx.close();
}

async function phoneSetup(browser, base, webBrowserName) {
  const P = 'phone';
  const ctx = await browser.newContext({ ...devices['iPhone 15 Pro'] });
  ctx.setDefaultTimeout(10000);
  const page = await ctx.newPage();
  const con = watchConsole(page, P);
  const { height } = page.viewportSize();

  await step(page, P, 'pairing code: fixing a character keeps the cursor there', async () => {
    await page.goto(`${base}/`);
    const code = page.locator('#pair-code');
    await code.waitFor();
    const dimmed = await code.evaluate((el) => getComputedStyle(el, '::placeholder').opacity) !== '1';
    await code.fill('ABCEFGH');
    assert(await code.inputValue() === 'ABCE-FGH', 'the code is not formatted');
    await code.evaluate((el) => el.setSelectionRange(3, 3));
    await page.keyboard.type('d');
    assert(await code.inputValue() === 'ABCD-EFGH', `typing in the middle gave ${await code.inputValue()}`);
    const caret = await code.evaluate((el) => el.selectionStart);
    assert(caret === 5, `the cursor jumped to ${caret} (expected 5, right after the new character and the dash)`);
    await code.evaluate((el) => el.setSelectionRange(2, 2));
    await page.keyboard.press('Backspace');
    assert(await code.inputValue() === 'ACDE-FGH' && await code.evaluate((el) => el.selectionStart) === 1, 'deleting in the middle moved the cursor away');
    await page.keyboard.type('b');
    assert(await code.inputValue() === 'ABCD-EFGH', 'the code could not be completed in place');
    // Right after the dash, Backspace takes the character before the dash (the dash alone would
    // come straight back, and the key would seem dead).
    await code.evaluate((el) => el.setSelectionRange(5, 5));
    await page.keyboard.press('Backspace');
    assert(await code.inputValue() === 'ABCE-FGH' && await code.evaluate((el) => el.selectionStart) === 3, `Backspace after the dash gave ${await code.inputValue()}`);
    await page.keyboard.type('d');
    assert(await code.inputValue() === 'ABCD-EFGH', 'the code could not be completed after deleting across the dash');
    assert(!dimmed, 'the placeholder is dimmed below readable contrast');
  });

  await step(page, P, 'setup on the phone: the way forward is on screen', async () => {
    await page.locator('form button[type="submit"]').tap();
    const start = page.getByRole('button', { name: 'Get started' });
    await start.waitFor();
    await page.waitForTimeout(400);
    const box = await start.boundingBox();
    assert(box.y + box.height <= height, `"Get started" ends at ${Math.round(box.y + box.height)} of ${height}`);
    assert(await page.locator('.rain').isHidden(), 'the background animation runs behind the setup text on a phone');
    await shot(page, P, 'onboarding-1-welcome');
  });

  await step(page, P, 'setup finished elsewhere: the message does not cover the message box', async () => {
    await postJSON(base, '/__preview/finish-setup');
    const toast = page.locator('.toast', { hasText: 'Oracle is set up and ready.' });
    await toast.waitFor();
    await composer(page).waitFor();
    await page.waitForTimeout(300);
    const t = await toast.boundingBox();
    const c = await page.locator('.composer').boundingBox();
    assert(t.y + t.height <= c.y + 1, `the message (${Math.round(t.y)}..${Math.round(t.y + t.height)}) covers the message box (from ${Math.round(c.y)})`);
    await shot(page, P, 'setup-finished-elsewhere');
  });

  await step(page, P, `no console errors (phone setup, ${webBrowserName})`, async () => {
    assert(con.errors.length === 0, `console errors: ${con.errors.join(' | ')}`);
  });
  await ctx.close();
}

/** The composer and the message column share their edges in a window too narrow for both gutters. */
async function narrowWindow(browser, base) {
  const P = 'desktop';
  const ctx = await browser.newContext({ viewport: { width: 1024, height: 768 }, deviceScaleFactor: 1 });
  ctx.setDefaultTimeout(10000);
  const page = await ctx.newPage();
  await step(page, P, 'narrow window: message box as wide as the messages', async () => {
    await page.goto(`${base}/`);
    await page.locator('.chat-link', { hasText: 'Explain how transformers work' }).click();
    await page.locator('.msg-assistant .msg-body').first().waitFor();
    await page.waitForTimeout(300);
    const x = await page.evaluate(() => {
      const md = document.querySelector('.msg-assistant .msg-body').getBoundingClientRect();
      const box = document.querySelector('.composer').getBoundingClientRect();
      return { left: [md.left, box.left], right: [md.right, box.right] };
    });
    assert(Math.abs(x.left[0] - x.left[1]) <= 1 && Math.abs(x.right[0] - x.right[1]) <= 1, `edges differ: ${JSON.stringify(x)}`);
    await shot(page, P, 'narrow-chat');
  });
  await ctx.close();
}

// ---------------------------------------------------------------------------------------------
// The real gateway (oracle.app.App) with tools/mockllama.py standing in for llama.cpp: the page is
// served, answered and policed by the code that ships, not by the preview's fake.
// ---------------------------------------------------------------------------------------------

const REAL_LAUNCHER = `
import asyncio, signal, sys
from pathlib import Path
from oracle.app import App
from oracle.config import Paths

async def main():
    app = App(Paths.at(Path(sys.argv[1])), headless=True, port=int(sys.argv[2]), server_path_override=sys.argv[3])
    await app.start()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()
    await asyncio.wait_for(app.stop(), 30)

asyncio.run(main())
`;

async function startRealOracle(python) {
  const port = await freePort();
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'oracle-smoke-'));
  const proc = spawn(python, ['-c', REAL_LAUNCHER, home, String(port), path.join(ROOT, 'tools', 'mockllama.py')], {
    cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'], env: { ...process.env, PYTHONPATH: ROOT },
  });
  servers.push(proc);
  proc.on('exit', () => fs.rmSync(home, { recursive: true, force: true }));
  let out = '';
  proc.stdout.on('data', (d) => { out += d; });
  proc.stderr.on('data', (d) => { out += d; });
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 300; i++) {
    if (proc.exitCode !== null) throw new Error(`Oracle exited early:\n${out}`);
    try {
      const res = await fetch(`${base}/api/status`);
      if (res.ok && (await res.json()).server?.state === 'running') return base;
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error(`Oracle did not start:\n${out.slice(-2000)}`);
}

async function realGateway(browser, python) {
  const P = 'real';
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  ctx.setDefaultTimeout(15000);
  const page = await ctx.newPage();
  const con = watchConsole(page, P);
  let base = '';

  await step(page, P, 'the page loads from the real gateway under its security headers', async () => {
    base = await startRealOracle(python);
    const res = await page.goto(`${base}/`);
    const headers = res.headers();
    assert(/default-src 'self'/.test(headers['content-security-policy'] || ''), 'no Content-Security-Policy on the page');
    assert(headers['x-frame-options'] === 'DENY', 'the page may be framed');
    await composer(page).waitFor();
    await page.waitForFunction(() => navigator.serviceWorker.getRegistration().then((r) => !!r), null, { timeout: 5000 });
    const auth = await page.evaluate(() => fetch('/api/auth').then((r) => r.json()));
    assert(auth.authenticated && auth.local, `this browser is not treated as the PC: ${JSON.stringify(auth)}`);
  });

  await step(page, P, 'choose a model and chat', async () => {
    await page.locator('.composer .model-btn').click();
    const row = page.locator('.model-picker .mp-row:not([aria-disabled="true"])').first();
    await row.waitFor();
    const name = (await row.locator('.mp-name').innerText()).trim();
    await row.click();
    await page.locator('.toast', { hasText: `Switched to ${name}` }).waitFor({ timeout: 20000 });
    await composer(page).click();
    await page.keyboard.type('Please think, then answer');
    await page.keyboard.press('Enter');
    await page.waitForURL(/#\/chat\//);
    await waitReplyDone(page, 30000);
    assert((await lastAssistant(page).locator('.msg-body').innerText()).trim().length > 0, 'the reply is empty');
    assert(/Thought for/.test(await lastAssistant(page).locator('.thinking-toggle').innerText()), 'the thinking is not shown');
    assert(/tok\/s/.test(await lastAssistant(page).locator('.msg-stats').innerText()), 'no speed line under the reply');
    await page.mouse.move(700, 450);
    await shot(page, P, 'chat');
  });

  await step(page, P, 'the chat and a changed setting are still there after a reload', async () => {
    await page.locator('.account-row').click();
    await page.locator('.settings').waitFor();
    const sw = page.getByRole('switch', { name: 'Background animation' });
    const was = await sw.getAttribute('aria-checked');
    await sw.click();
    await page.waitForFunction((v) => fetch('/api/settings').then((r) => r.json()).then((s) => String(s.digitalRain) !== v), was);
    await page.keyboard.press('Escape');
    await page.locator('.settings').waitFor({ state: 'detached' });
    await page.reload();
    await page.locator('.msg-user .bubble', { hasText: 'Please think, then answer' }).waitFor();
    await page.locator('.msg-assistant .msg-body').first().waitFor();
    assert(await page.locator('.chat-row').count() === 1, 'the chat is not in the list');
    const settings = await page.evaluate(() => fetch('/api/settings').then((r) => r.json()));
    assert(String(settings.digitalRain) !== was, 'the setting was not kept');
  });

  await step(page, P, 'no console errors (real gateway)', async () => {
    assert(con.errors.length === 0, `console errors: ${con.errors.join(' | ')}`);
  });
  await ctx.close();
}

// ---------------------------------------------------------------------------------------------
// Phone (iPhone 15 Pro)
// ---------------------------------------------------------------------------------------------

async function swipe(page, from, to) {
  await page.evaluate(([fx, fy, tx, ty]) => {
    const target = document.elementFromPoint(fx, fy) || document.body;
    const mk = (x, y) => new Touch({ identifier: 1, target, clientX: x, clientY: y, pageX: x, pageY: y });
    const fire = (type, x, y) => target.dispatchEvent(new TouchEvent(type, {
      bubbles: true, cancelable: true, touches: type === 'touchend' ? [] : [mk(x, y)], changedTouches: [mk(x, y)],
    }));
    fire('touchstart', fx, fy);
    for (let i = 1; i <= 8; i++) fire('touchmove', fx + ((tx - fx) * i) / 8, fy + ((ty - fy) * i) / 8);
    fire('touchend', tx, ty);
  }, [from[0], from[1], to[0], to[1]]);
}

async function phone(browser, base, P = 'phone') {
  const ctx = await browser.newContext({ ...devices['iPhone 15 Pro'] });
  ctx.setDefaultTimeout(10000);
  const page = await ctx.newPage();
  const con = watchConsole(page, P);
  const { width, height } = page.viewportSize();

  await step(page, P, 'pairing screen', async () => {
    await page.goto(`${base}/`);
    await page.locator('#pair-code').waitFor();
    const hint = await page.locator('#pair-msg .field-hint').innerText();
    assert(/Settings → Connect iPhone/.test(hint) && !/taskbar/.test(hint), `wrong hint on another device: ${hint}`);
    await page.waitForTimeout(400);
    await shot(page, P, 'pairing');
  });

  const page2 = await ctx.newPage();
  const con2 = watchConsole(page2, P);
  await page.close();

  await step(page2, P, 'pair via #pair= link', async () => {
    await page2.goto(`${base}/#pair=${PAIR_CODE.toLowerCase()}`);
    await composer(page2).waitFor({ timeout: 10000 });
    await page2.waitForTimeout(700);
    await shot(page2, P, 'new-chat');
    assert(await page2.locator('.tip').count() === 1, 'the Add to Home Screen tip should show after pairing by link');
  });

  await step(page2, P, 'drawer (button)', async () => {
    await page2.locator('.topbar').getByRole('button', { name: 'Open chats' }).click();
    await page2.locator('.app.drawer-open').waitFor();
    await page2.waitForTimeout(350);
    await shot(page2, P, 'drawer');
    await page2.locator('.drawer-scrim').click({ position: { x: width - 20, y: height / 2 } });
    await page2.locator('.app:not(.drawer-open)').waitFor();
  });

  await step(page2, P, 'drawer (edge swipe)', async () => {
    // Playwright's WebKit build can't make touch events from a script ("Illegal constructor");
    // the swipe is then covered by the Chromium pass only.
    const canTouch = await page2.evaluate(() => {
      try { return !!new Touch({ identifier: 1, target: document.body }); } catch { return false; }
    });
    if (!canTouch) { log(`  note (${P}): this engine can't make touch events in a test, swipe not checked`); return; }
    await swipe(page2, [4, height / 2], [260, height / 2]);
    await page2.locator('.app.drawer-open').waitFor({ timeout: 2000 });
    await page2.waitForTimeout(300);
    await swipe(page2, [250, height / 2], [20, height / 2]);
    await page2.locator('.app:not(.drawer-open)').waitFor({ timeout: 2000 });
  });

  await step(page2, P, 'chat', async () => {
    await composer(page2).tap();
    await composer(page2).fill('Show me some markdown on my phone');
    await page2.locator('.send-btn').tap();
    await page2.waitForURL(/#\/chat\//);
    await waitReplyDone(page2);
    await page2.waitForTimeout(300);
    await shot(page2, P, 'chat');
    await page2.locator('.scroller').evaluate((el) => { el.scrollTop = 0; });
    await page2.waitForTimeout(200);
    await shot(page2, P, 'chat-top');
    await page2.locator('.scroller').evaluate((el) => { el.scrollTop = el.scrollHeight; });
  });

  await step(page2, P, 'what a finger taps on is at least 44 px', async () => {
    const small = [];
    const check = async (name, selector, { w = 44, h = 44 } = {}) => {
      const size = await hitSize(page2, selector);
      if (!size || size.w < w - 0.5 || size.h < h - 0.5) small.push(`${name} ${size ? `${size.w}x${size.h}` : 'not found'}`);
    };
    await check('Send', '.send-btn');
    await check('Add images', '.attach-btn');
    await check('model button', '.composer .model-btn', { w: 0 });
    await check('Copy reply', '.msg-assistant:last-of-type .msg-actions .icon-btn');
    await page2.locator('.topbar').getByRole('button', { name: 'Open chats' }).tap();
    await page2.locator('.app.drawer-open').waitFor();
    await page2.waitForTimeout(350);
    await check('chat row “…”', '.chat-row .chat-more');
    await page2.locator('.drawer-scrim').click({ position: { x: width - 20, y: height / 2 } });
    await page2.locator('.app:not(.drawer-open)').waitFor();
    assert(small.length === 0, `too small to tap: ${small.join(', ')}`);
  });

  await step(page2, P, 'composer above the keyboard', async () => {
    await composer(page2).tap();
    const kb = 336; // a typical iPhone keyboard height
    await page2.evaluate((kbH) => {
      const vv = window.visualViewport;
      const h = window.innerHeight - kbH;
      Object.defineProperty(vv, 'height', { get: () => h, configurable: true });
      vv.dispatchEvent(new Event('resize'));
    }, kb);
    await page2.locator('.app.kb-open').waitFor({ timeout: 2000 });
    await page2.waitForTimeout(250);
    const box = await page2.locator('.composer').boundingBox();
    assert(box && box.y + box.height <= height - kb + 1, `composer bottom ${box && box.y + box.height} is under the keyboard (${height - kb})`);
    const gap = await page2.locator('.scroller').evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight);
    assert(gap < 48, `the conversation should stay pinned to the latest message (${gap}px from the bottom)`);
    await shot(page2, P, 'keyboard');
    await page2.evaluate(() => {
      delete window.visualViewport.height; // back to the prototype getter
      window.visualViewport.dispatchEvent(new Event('resize'));
    });
    await page2.locator('.app:not(.kb-open)').waitFor({ timeout: 2000 });
    await page2.evaluate(() => document.activeElement?.blur());
  });

  await step(page2, P, 'model picker sheet', async () => {
    await page2.locator('.composer .model-btn').tap();
    await page2.locator('.sheet .mp-row').first().waitFor();
    await page2.waitForTimeout(300);
    await shot(page2, P, 'model-picker');
    await page2.locator('.sheet-scrim').click({ position: { x: 20, y: 40 } });
    await page2.locator('.sheet').waitFor({ state: 'detached' });
  });

  await step(page2, P, 'chat menu sheet', async () => {
    await page2.locator('.topbar').getByRole('button', { name: 'Chat options' }).tap();
    await page2.locator('.sheet [role="menuitem"]').first().waitFor();
    await page2.waitForTimeout(300);
    await shot(page2, P, 'chat-menu');
    await page2.locator('.sheet-scrim').click({ position: { x: 20, y: 40 } });
    await page2.locator('.sheet').waitFor({ state: 'detached' });
  });

  await step(page2, P, 'settings', async () => {
    await page2.locator('.topbar').getByRole('button', { name: 'Open chats' }).tap();
    await page2.locator('.app.drawer-open').waitFor();
    await page2.waitForTimeout(300);
    await page2.locator('.account-row').tap();
    await page2.locator('.settings').waitFor();
    await page2.waitForTimeout(350);
    await shot(page2, P, 'settings');
    for (const tab of ['general', 'models', 'iphone', 'remote', 'engine', 'logs', 'about']) {
      await page2.locator(`.settings-tab[data-tab="${tab}"]`).tap();
      await page2.locator('.settings.show-page .settings-page h1').first().waitFor();
      await page2.waitForTimeout(tab === 'iphone' || tab === 'logs' ? 700 : 300);
      await shot(page2, P, `settings-${tab}`);
      // The phone is a paired device: none of the PC-only controls.
      if (tab === 'general') {
        assert(await page2.getByRole('switch', { name: 'Start with Windows' }).count() === 0, '"Start with Windows" on the phone');
        assert(await page2.locator('.settings-page .pc-only-note', { hasText: 'Start with Windows' }).count() === 1, 'no line saying where to change "Start with Windows" on the phone');
      }
      if (tab === 'general') {
        const sw = await hitSize(page2, '.settings-page .switch');
        assert(sw && sw.w >= 43.5 && sw.h >= 43.5, `a settings switch reacts to only ${sw && `${sw.w}x${sw.h}`}`);
        const seg = await hitSize(page2, '.settings-page .segmented button');
        assert(!seg || seg.h >= 39.5, `a segmented button is ${seg && seg.h}px high`);
      }
      if (tab === 'models') {
        // Cancel and "Delete partial files" on a model card are small icons with a finger-sized area.
        await page2.locator('.settings-page .segmented [data-value="download"]').tap();
        const card = page2.locator('.settings .card', { hasText: 'gpt-oss 20B' });
        await card.getByRole('button', { name: 'Download', exact: true }).tap();
        await card.getByRole('progressbar').waitFor();
        const centre = (sel) => page2.locator(sel).first().evaluate((el) => el.scrollIntoView({ block: 'center' }));
        await centre('.settings .card .dl-progress .icon-btn');
        const cancel = await hitSize(page2, '.settings .card .dl-progress .icon-btn');
        assert(cancel && cancel.w >= 43.5 && cancel.h >= 43.5, `"Cancel download" reacts to only ${cancel && `${cancel.w}x${cancel.h}`}`);
        await previewHelper(base, 'fail-downloads');
        await card.locator('.dl-note', { hasText: 'The download stopped' }).waitFor();
        await centre('.settings .card .dl-failed .icon-btn');
        const remove = await hitSize(page2, '.settings .card .dl-failed .icon-btn');
        assert(remove && remove.w >= 43.5 && remove.h >= 43.5, `"Delete partial files" reacts to only ${remove && `${remove.w}x${remove.h}`}`);
        const again = await hitSize(page2, '.settings .card .dl-failed .btn');
        assert(again && again.h >= 39.5, `"Continue download" is ${again && again.h}px high`);
        await shot(page2, P, 'settings-download-failed');
        await card.getByRole('button', { name: /Delete partial files/ }).tap();
        await card.getByRole('button', { name: 'Download', exact: true }).waitFor();
      }
      if (tab === 'engine') {
        const cut = await page2.locator('.engine-version > span').first().evaluate((el) => el.scrollWidth > el.clientWidth);
        assert(!cut, 'the installed llama.cpp version is cut off');
      }
      if (tab === 'iphone') assert(await page2.locator('.pair-code').count() === 0, 'a pairing code on the phone');
      if (tab === 'remote') assert(await page2.locator('.settings-page .segmented').count() === 0, 'the remote access switch on the phone');
      await page2.locator('.settings-sheet-head .sheet-back').tap();
      await page2.locator('.settings:not(.show-page)').waitFor();
    }
    await page2.locator('.settings-done').tap();
    await page2.locator('.settings').waitFor({ state: 'detached' });
  });

  await step(page2, P, 'no console errors', async () => {
    const all = [...con.errors, ...con2.errors];
    assert(all.length === 0, `console errors: ${all.join(' | ')}`);
  });
  await ctx.close();
}

// ---------------------------------------------------------------------------------------------

async function main() {
  fs.mkdirSync(SHOTS, { recursive: true });
  for (const f of fs.readdirSync(SHOTS)) if (/^(desktop|phone|phone-webkit|paired|real)-.*\.png$/.test(f)) fs.unlinkSync(path.join(SHOTS, f));
  const python = findPython();
  const only = (process.env.ORACLE_SMOKE_ONLY || '').split(',').map((x) => x.trim()).filter(Boolean);
  const wanted = (name) => !only.length || only.includes(name);
  const preview = (flags) => startPreview(python, flags);
  const browser = await chromium.launch();
  try {
    if (wanted('setup')) {
      log('Desktop (1440x900): pairing and first run');
      await desktopSetup(browser, await preview(['--unauth', '--first-run'])); // this PC with "Require pairing on this PC" on
    }
    if (wanted('elsewhere')) {
      log('Desktop (1440x900): first run finished elsewhere');
      await setupFinishedElsewhere(browser, await preview(['--first-run']));
    }
    let appBase = '';
    if (wanted('app') || wanted('paired')) appBase = await preview([]);
    if (wanted('app')) {
      log('Desktop (1440x900): app');
      await desktopApp(browser, appBase);
      await narrowWindow(browser, appBase);
    }
    if (wanted('behaviour')) {
      log('Desktop (1440x900): slow answers, lost connections, a second device');
      await desktopBehaviour(browser, await preview([]));
    }
    if (wanted('problems')) {
      log('Desktop (1440x900): first run with problems');
      await setupProblems(browser, await preview(['--first-run']));
    }
    if (wanted('paired')) {
      log('Desktop (1440x900): paired device');
      await pairedSetup(browser, await preview(['--remote', '--first-run']));
      await desktopPaired(browser, appBase);
    }
    if (wanted('phone')) {
      log('Phone (iPhone 15 Pro)');
      await phoneSetup(browser, await preview(['--remote', '--first-run']), 'Chromium');
      await phone(browser, await preview(['--remote'])); // the phone is a paired device
      // Safari's engine, when Playwright has it: what an iPhone really runs.
      if (fs.existsSync(webkit.executablePath())) {
        log('Phone (iPhone 15 Pro, WebKit)');
        const safari = await webkit.launch();
        try {
          await phoneSetup(safari, await preview(['--remote', '--first-run']), 'WebKit');
          await phone(safari, await preview(['--remote']), 'phone-webkit');
        } finally {
          await safari.close();
        }
      } else {
        log('  (WebKit is not installed: the phone part ran in Chromium only. "npx playwright install webkit" adds it.)');
      }
    }
    if (wanted('real')) {
      log('Desktop (1440x900): the real gateway with a stand-in for llama.cpp');
      await realGateway(browser, python);
    }
  } finally {
    await browser.close();
  }
  log(`\n${passed} passed, ${failures.length} failed. Screenshots: ${SHOTS}`);
  if (failures.length) {
    for (const f of failures) log(`  - ${f}`);
    process.exitCode = 1;
  }
}

try {
  await main();
} catch (err) {
  console.error(err);
  process.exitCode = 1;
} finally {
  for (const p of servers) p.kill();
}
