// End-to-end smoke test of the web app against tools/ui_preview.py (a fake of the whole API).
//
//   node tests/web/smoke.mjs
//
// Starts the preview server on free ports, drives Chromium at 1440x900 (desktop) and as an
// iPhone 15 Pro, and checks: no console errors, pairing (wrong code, then #pair=ABCD-EFGH),
// first-run setup, streaming markdown (code block + copy, table), thinking collapse/expand, Stop,
// errors, model switch with progress, sidebar search/rename/star/delete, every settings tab, the
// connection banner, the phone drawer (button + edge swipe) and the composer above the on-screen
// keyboard. Screenshots go to $ORACLE_SHOTS (default /tmp/claude-0/oracle-shots/). Exits non-zero
// on any failure. Needs Playwright with Chromium already installed and Python with aiohttp + segno
// ($ORACLE_PYTHON to pick the interpreter).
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
const { chromium, devices } = playwright.default || playwright;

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
  const w = { errors: [], allow: [] };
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
      await install.click();
      await page2.locator('.install-status').waitFor();
      await page2.waitForTimeout(1200);
      await shot(page2, P, 'onboarding-2-installing');
      await cont.waitFor({ timeout: 15000 });
      await shot(page2, P, 'onboarding-2-installed');
    }
    await cont.click();
    await page2.locator('.choice').first().waitFor();
    await page2.waitForTimeout(300);
    await shot(page2, P, 'onboarding-3-model');
    const next = page2.getByRole('button', { name: 'Continue' });
    if (await next.isDisabled()) {
      // Nothing on disk yet: download the first recommendation.
      await page2.locator('.choice').getByRole('button', { name: 'Download' }).first().click();
      await page2.locator('.choice .card-progress').waitFor();
      await page2.waitForTimeout(1200);
      await shot(page2, P, 'onboarding-3-downloading');
      await page2.waitForFunction(() => [...document.querySelectorAll('.onboard-actions .btn-primary')].some((b) => !b.disabled), null, { timeout: 15000 });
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

async function phone(browser, base) {
  const P = 'phone';
  const ctx = await browser.newContext({ ...devices['iPhone 15 Pro'] });
  ctx.setDefaultTimeout(10000);
  const page = await ctx.newPage();
  const con = watchConsole(page, P);
  const { width, height } = page.viewportSize();

  await step(page, P, 'pairing screen', async () => {
    await page.goto(`${base}/`);
    await page.locator('#pair-code').waitFor();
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
  for (const f of fs.readdirSync(SHOTS)) if (/^(desktop|phone)-.*\.png$/.test(f)) fs.unlinkSync(path.join(SHOTS, f));
  const python = findPython();
  const [setupBase, appBase, phoneBase] = await Promise.all([
    startPreview(python, ['--unauth', '--first-run']),
    startPreview(python, []),
    startPreview(python, ['--unauth']),
  ]);
  const browser = await chromium.launch();
  try {
    log('Desktop (1440x900): pairing and first run');
    await desktopSetup(browser, setupBase);
    log('Desktop (1440x900): app');
    await desktopApp(browser, appBase);
    log('Phone (iPhone 15 Pro)');
    await phone(browser, phoneBase);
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
