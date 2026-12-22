// Run from a checkout with Node 20+ and Playwright installed. Uses only bundled
// files and synthetic API responses, in a temporary Chromium profile.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const { chromium } = require('playwright');

async function run() {
  const root = path.resolve('web');
  const browser = await chromium.launch({
    channel: process.env.ORACLE_BROWSER || (process.platform === 'win32' ? 'chrome' : undefined),
    headless: true, args:['--disable-background-networking','--disable-gpu']
  });
  try {
    const page = await browser.newPage({ viewport:{width:1366,height:820}, serviceWorkers:'block' });
    page.setDefaultTimeout(4500);
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.origin !== 'http://127.0.0.1:18484') return route.abort();
      const p = url.pathname;
      if(p.startsWith('/api/')) {
        const data = {
          '/api/auth': { authenticated:true, local:true }, '/api/settings': { digitalRain:true, userName:'', webSearch:true },
          '/api/status': { firstRun:false, ready:true, model:{vision:true}, features:['tools'] },
          '/api/chats': [], '/api/projects': [],
          '/api/models': { models:[], current:'' }
        };
        if (p === '/api/events') return route.fulfill({contentType:'text/event-stream',body:': ready\n\n'});
        return route.fulfill({json:data[p] || {}});
      }
      const file = path.resolve(root, '.'+(p==='/'?'/index.html':p));
      if (!file.startsWith(root+path.sep) || !fs.existsSync(file)) return route.abort();
      return route.fulfill({path:file});
    });
    const check = async (color,theme) => {
      assert.equal(await page.locator('body').evaluate(el=>getComputedStyle(el).backgroundColor),color);
      assert.equal(await page.locator('meta[name="theme-color"]').getAttribute('content'),theme);
    };
    const shot = async name => {
      if(process.argv.includes('--screens')) await page.screenshot({path:name+'.png'});
    };
    await page.goto('http://127.0.0.1:18484/#/new');
    try {
      await page.locator('.composer-input').first().waitFor();
      await check('rgb(250, 249, 245)','#faf9f5');
      assert.equal(await page.locator('.sidebar-foot input[type=search]').count(),1);
      const box=page.locator('.composer-input').first();
      await box.focus();
      await page.keyboard.type('/');
      const menu=page.locator('.tools-menu');
      await menu.waitFor();
      await page.keyboard.press('ArrowDown');
      assert.equal(await menu.evaluate(el=>el.contains(document.activeElement)),true);
      await page.keyboard.press('Escape');
      await menu.waitFor({state:'hidden'});
      assert.equal(await box.inputValue(),'');
      await page.keyboard.type('/home/example');
      assert.equal(await box.inputValue(),'/home/example');
      assert.equal(await menu.count(),0);
      await box.fill('A test draft');
      await shot('oracle-paper');
      await page.keyboard.press('Control+k');
      await page.locator('[role=combobox]:visible').first().waitFor();
      await page.keyboard.press('Escape');
      await page.evaluate(()=>location.hash='#/settings/appearance');
      const group=page.getByRole('radiogroup',{name:'Theme',exact:true});
      const selected=group.locator('button[aria-checked="true"][tabindex="0"]');
      await selected.focus();
      await page.keyboard.press('End');
      assert.equal(await selected.textContent(),'Blue');
      await page.keyboard.press('Home');
      assert.equal(await selected.textContent(),'Light');
      await page.keyboard.press('ArrowDown');
      assert.equal(await selected.textContent(),'Dark');
      assert.equal(await group.locator('button[tabindex="0"]').count(),1);
      await check('rgb(38, 38, 36)','#262624');
      await shot('oracle-settings');
      await page.reload();
      await page.getByText('Blue',{exact:true}).first().waitFor();
      await check('rgb(38, 38, 36)','#262624');
      await page.getByText('Blue',{exact:true}).first().click();
      await check('rgb(5, 12, 23)','#050c17');
      assert.equal(await page.locator('html').evaluate(el=>el.classList.contains('theme-blue')),true);
      await page.getByText('Light',{exact:true}).first().click();
      await check('rgb(250, 249, 245)','#faf9f5');
      await page.evaluate(()=>location.hash='#/new');
      const input=page.locator('.composer-input').first();
      await input.waitFor();
      assert.equal(await page.locator('.rain-main:visible').count(),0);
      assert.equal(await page.locator('main').first().evaluate(el=>getComputedStyle(el).backgroundImage),'none');
      for(const [width,height] of [[3440,1440],[840,620],[390,844],[1280,720],[899,660],[900,660],[320,568],[375,640],[480,320],[840,400],[1024,550],[900,520],[720,480]]) {
        await page.setViewportSize({width,height});
        await input.waitFor();
        // An old desktop height must never leave the composer below the window.
        const immediate=await input.boundingBox();
        assert.ok(immediate && immediate.y+immediate.height<=height+1,'Immediate resize at '+width);
        await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
        const b = await input.boundingBox();
        assert.ok(b && b.x>=0 && b.x+b.width<=width+1 && b.y>=0 && b.y+b.height<=height+1, 'Composer bounds at '+width);
        const bar=page.locator('.composer-bar').first();
        const controls=await bar.boundingBox();
        assert.ok(controls && controls.y+controls.height<=height+1, 'Composer actions at '+width);
        assert.ok(await bar.evaluate(el=>el.scrollWidth<=el.clientWidth+1), 'Toolbar overflow at '+width);
        // The actions of a retried answer need more room than a single new reply.
        const fits=await page.evaluate(()=>{
          const host=document.createElement('div');
          host.className='msg-assistant is-last';
          host.style.cssText='position:fixed;left:26px;top:8px;width:calc(100vw - 52px);max-width:720px;visibility:hidden';
          const row=document.createElement('div');row.className='msg-actions';
          const append=(parent,tag,cls,text='')=>{
            const child=document.createElement(tag);child.className=cls;child.textContent=text;parent.append(child);return child;
          };
          const versions=append(row,'span','msg-versions-slot');
          append(versions,'button','icon-btn ver-btn');append(versions,'span','ver-label','2 / 2');append(versions,'button','icon-btn ver-btn');
          for(let i=0;i<6;i++)append(row,'button','icon-btn');
          const info=append(row,'span','msg-metadata');
          const time=append(info,'time','msg-time','12:58 PM');
          append(info,'span','msg-stats','A local model with a long name and context details');
          host.append(row);document.body.append(host);
          try{
            const bounds=row.getBoundingClientRect();
            return row.scrollWidth<=row.clientWidth+1 && [...row.querySelectorAll('button'),time].every(item=>{
              const b=item.getBoundingClientRect();
              return b.width>0 && b.left>=bounds.left-1 && b.right<=bounds.right+1 && b.bottom<=bounds.bottom+1;
            });
          }finally{host.remove()}
        });
        assert.ok(fits,'Reply buttons or timestamp clipped at '+width);
        if(width===390) await shot('oracle-compact');
        if(width===480) await shot('oracle-landscape');
      }
      assert.deepEqual(errors, []);
      console.log('Passed slash tools, path entry, three themes, reload, search, wide and compact composer and reply actions.');
    } catch(error) {
      console.error('Page errors', errors, (await page.locator('body').innerText()).slice(0,320));
      throw error;
    }
  } finally { await browser.close(); }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
