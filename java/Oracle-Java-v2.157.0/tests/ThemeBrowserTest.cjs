// Run from a checkout with Node 20+ and Playwright installed. Uses only bundled
// files and synthetic API responses, in a temporary Chromium profile.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const { chromium } = require('playwright');

async function run() {
  const root = path.resolve('web');
  const output = process.env.ORACLE_THEME_SCREEN_DIR;
  if (process.argv.includes('--screens') && output) fs.mkdirSync(output,{recursive:true});
  const browser = await chromium.launch({
    channel: process.env.ORACLE_BROWSER || (process.platform === 'win32' ? 'chrome' : undefined),
    headless: true, args:['--disable-background-networking','--disable-gpu']
  });
  try {
    const page = await browser.newPage({ viewport:{width:1366,height:820}, serviceWorkers:'block',
      reducedMotion:'no-preference', offline:true });
    page.setDefaultTimeout(4500);
    const errors = [];
    let settings={digitalRain:true, rainStrength:'quiet', userName:'', webSearch:true};
    const model={id:'fixture', name:'Local model', vision:true, state:'loaded'};
    const device={state:'unpaired',name:'Example phone'};
    const helper={id:'a1', name:'Studio Mac'};
    const remote={id:'remote@a1',name:'Studio model · Studio Mac',where:helper,machine:helper,source:'machine',state:'loaded'};
    let current=model, localClient=true, machineReads=0, modelReads=0, refreshes=0, failRefresh=false;
    const writes=[];
    const machines={version:1,enabled:false,mode:'off',pool:'off',tag:'b123',rpcSupported:true,
      active:[],message:'',helpers:[
        {...helper,enabled:true,online:true,ready:true,router:true,memoryBytes:12*1024**3,models:1},
        {id:'b2',name:'Graphics computer',enabled:true,busy:true,online:true,router:true,models:2},
        {id:'c3',name:'Notebook',enabled:false,online:false},
      ]};
    const date=new Date().toISOString();
    const sample={id:'0000000000000001', title:'A Java countdown', updatedAt:date, createdAt:date};
    const messages=[
      {id:'0000000000000002',role:'user',createdAt:date,content:'How can I count down from three in Java?'},
      {id:'0000000000000003',role:'assistant',createdAt:date,modelName:model.name,
        content:['Start at **3** and subtract one after each pass. The loop stops when the number reaches zero.',
          '', '```java', 'for (int i = 3; i > 0; i--) {', '    System.out.println(i);', '}',
          'System.out.println("Go!");', '```', '', 'This prints `3`, `2`, `1` and `Go!` on separate lines.'].join('\n')}
    ];
    // A route.fulfill() event stream closes immediately, leaving a reconnect
    // notice over every screenshot. Simulate an open local connection instead.
    await page.addInitScript(()=>{
      const original=window.fetch;
      window.fetch=(url,init)=>{
        if(new URL(url,location.href).pathname!=='/api/events') return original(url,init);
        const stream=new ReadableStream({start(controller){
          controller.enqueue(new TextEncoder().encode(': ready\n\n'));
          init.signal?.addEventListener('abort',()=>controller.close(),{once:true});
        }});
        return Promise.resolve(new Response(stream,{headers:{'Content-Type':'text/event-stream'}}));
      };
    });
    page.on('pageerror', e => errors.push(e.message));
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.origin !== 'http://127.0.0.1:18484') return route.abort();
      const p = url.pathname;
      if (p==='/state') return route.fulfill({json:device});
      if (['/device.html','/device.css','/device.js'].includes(p))
        return route.fulfill({path:path.join(root,'device',p.slice(1))});
      if(p.startsWith('/api/')) {
        if(p==='/api/machines/refresh'){
          assert.equal(route.request().method(),'POST');
          assert.deepEqual(route.request().postDataJSON(),{});
          refreshes++;
          if(failRefresh)return route.fulfill({status:503,json:{error:'Helper check failed.'}});
          return route.fulfill({json:machines});
        }
        if(p==='/api/machines'){
          if(route.request().method()==='GET') machineReads++;
          else {
            assert.equal(route.request().method(),'PUT');
            const body=route.request().postDataJSON();
            writes.push(body);
            if(body.version!==machines.version)return route.fulfill({status:409,json:{error:'Outdated version.'}});
            machines.version++;
            Object.assign(machines,{enabled:body.enabled,mode:body.mode,pool:body.pool});
            for(const machine of machines.helpers)machine.enabled=!body.disabled.includes(machine.id);
          }
          return route.fulfill({json:machines});
        }
        if(p==='/api/models')modelReads++;
        if(p==='/api/models/select')current=route.request().postDataJSON().id===remote.id ? remote : model;
        if(p==='/api/settings' && route.request().method()==='PUT') settings=route.request().postDataJSON();
        const data = {
          '/api/auth': { authenticated:true, local:localClient }, '/api/settings': settings,
          '/api/status': { firstRun:false, ready:true, model:current, features:['tools'] },
          '/api/chats': [sample], ['/api/chats/'+sample.id]: {...sample,messages}, '/api/projects': [],
          '/api/models': { models:machines.enabled && machines.helpers[0].enabled ? [model,remote]:[model], current:current.id }
        };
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
    const fonts=['ChakraPetch-Regular.ttf','ChakraPetch-SemiBold.ttf','ShareTechMono-Regular.ttf']
      .map(name=>'/assets/fonts/'+name);
    const checkFonts=async()=>{
      const report=await page.evaluate(async paths=>{
        await document.fonts.ready;
        const faces=Array.from(document.fonts,face=>[face.family,face.weight,face.status].join(':')).sort();
        const loaded=performance.getEntriesByType('resource').map(e=>new URL(e.name).pathname);
        const shell=await (await fetch('/sw.js')).text();
        return {faces,missing:paths.filter(p=>!loaded.includes(p) || !shell.includes("'"+p+"'"))};
      },fonts);
      assert.deepEqual(report.faces,['Chakra Petch:400:loaded','Chakra Petch:600:loaded','Share Tech Mono:400:loaded']);
      assert.deepEqual(report.missing,[],'The installed app must cache the same local fonts.');
    };
    const expectFont=async(selector,expected)=>{
      const family=await page.locator(selector).first().evaluate(el=>getComputedStyle(el).fontFamily.split(',')[0].replace(/["']/g,''));
      assert.equal(family,expected,selector);
    };
    const shot = async name => {
      if(process.argv.includes('--screens')) {
        await page.locator('.greeting-scramble').first().waitFor({state:'hidden'});
        await page.screenshot({path:path.join(output || '.',name+'.png'),animations:'disabled'});
      }
    };
    const matrix=()=>check('rgb(3, 7, 5)','#030705');
    const rain=page.locator('.rain-main');
    const pixels=async color=>{
      await page.waitForFunction(expected=>{
        const c=document.querySelector('.rain-main');
        if(!c?.width || !c?.height || c.hidden) return false;
        const data=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
        for(let i=0;i<data.length;i+=4) {
          if(data[i+3]<8)continue;
          if(expected==='green' ? data[i+1]>data[i+2]+30 : data[i+2]>data[i+1]+14)return true;
        }
        return false;
      },color);
    };
    await page.goto('http://127.0.0.1:18484/#/new');
    try {
      await page.locator('.composer-input').first().waitFor();
      await matrix();
      await checkFonts();
      await expectFont('.composer-input','Chakra Petch');
      await expectFont('.greeting','Chakra Petch');
      await expectFont('.search-kbd','Share Tech Mono');
      await pixels('green');
      await shot('oracle-matrix');
      // Simulate earlier palettes, without changing anyone's actual preferences.
      for(const legacy of ['paper','blue','dark']){
        await page.evaluate(theme=>{
          localStorage.setItem('oracle.theme',theme);
          localStorage.setItem('oracle.codeWrap','wrap');
        },legacy);
        await page.reload();
        await page.locator('.composer-input').first().waitFor();
        await matrix();
        assert.equal(await page.locator('html.theme-matrix.code-wrap').count(),1);
      }
      await page.emulateMedia({reducedMotion:'reduce'});
      await rain.waitFor({state:'hidden'});
      await page.reload();
      await page.locator('.composer-input').first().waitFor();
      await matrix();
      assert(await rain.isHidden());
      await page.emulateMedia({reducedMotion:'no-preference'});
      await pixels('green');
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
      await shot('oracle-matrix-draft');
      await page.keyboard.press('Control+k');
      await page.locator('[role=combobox]:visible').first().waitFor();
      await page.keyboard.press('Escape');
      await page.evaluate(()=>location.hash='#/settings/appearance');
      const group=page.getByRole('radiogroup',{name:'Theme',exact:true});
      const selected=group.locator('button[aria-checked="true"][tabindex="0"]');
      assert.equal(await selected.textContent(),'Matrix');
      await shot('oracle-matrix-settings');
      for(const width of [320,390,900,1366]) {
        await page.setViewportSize({width,height:820});
        await group.scrollIntoViewIfNeeded();
        assert(await group.evaluate(el=>el.scrollWidth<=el.clientWidth+1 &&
          [...el.children].every(b=>b.scrollWidth<=b.clientWidth+1)), 'Theme controls at '+width);
        if(width===320)await shot('oracle-matrix-settings-compact');
      }
      await selected.focus();
      await page.keyboard.press('End');
      assert.equal(await selected.textContent(),'Blue');
      await pixels('blue');
      await page.keyboard.press('Home');
      assert.equal(await selected.textContent(),'Matrix');
      await pixels('green');
      await page.keyboard.press('ArrowDown');
      assert.equal(await selected.textContent(),'Light');
      await page.keyboard.press('ArrowDown');
      assert.equal(await selected.textContent(),'Dark');
      assert.equal(await group.locator('button[tabindex="0"]').count(),1);
      await check('rgb(38, 38, 36)','#262624');
      await expectFont('.appearance-preview .md','Chakra Petch');
      await shot('oracle-settings');
      await page.reload();
      await page.getByText('Blue',{exact:true}).first().waitFor();
      await check('rgb(38, 38, 36)','#262624');
      await page.getByText('Blue',{exact:true}).first().click();
      await check('rgb(5, 12, 23)','#050c17');
      assert.equal(await page.locator('html').evaluate(el=>el.classList.contains('theme-blue')),true);
      await page.getByText('Light',{exact:true}).first().click();
      await page.reload();
      await selected.waitFor();
      assert.equal(await selected.textContent(),'Light');
      await check('rgb(250, 249, 245)','#faf9f5');
      await expectFont('.appearance-preview .md','Chakra Petch');
      await page.evaluate(()=>location.hash='#/new');
      const input=page.locator('.composer-input').first();
      await input.waitFor();
      assert.equal(await page.locator('.rain-main:visible').count(),0);
      assert.equal(await page.locator('main').first().evaluate(el=>getComputedStyle(el).backgroundImage),'none');
      await shot('oracle-paper');
      await page.evaluate(()=>location.hash='#/settings/appearance');
      const motion=page.getByRole('radiogroup',{name:'Background animation',exact:true});
      const chooseRain=async label=>{
        const saved=page.waitForResponse(res=>res.url().endsWith('/api/settings') && res.request().method()==='PUT');
        await motion.getByRole('radio',{name:label}).click();
        await saved;
      };
      await chooseRain('Off');
      await group.getByRole('radio',{name:'Matrix'}).click();
      await page.reload();
      await selected.waitFor();
      await matrix();
      assert.equal(await motion.locator('[aria-checked="true"]').textContent(),'Off');
      assert(await rain.isHidden());
      await chooseRain('Full');
      await pixels('green');
      assert.equal(await page.locator('main').first().getAttribute('data-rain'),'full');
      await page.evaluate(()=>location.hash='#/new');
      await group.waitFor({state:'hidden'});
      await shot('oracle-matrix-full');
      await page.evaluate(()=>location.hash='#/settings/appearance');
      await chooseRain('Quiet');
      await page.evaluate(()=>location.hash='#/new');
      await group.waitFor({state:'hidden'});
      await input.fill('');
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
        if(width===3440) await shot('oracle-matrix-wide');
        if(width===390) await shot('oracle-compact');
        if(width===480) await shot('oracle-landscape');
      }
      await page.setViewportSize({width:1366,height:820});
      await page.evaluate(id=>location.hash='#/chat/'+id,sample.id);
      const code=page.locator('.md-code').first();
      await code.waitFor();
      await expectFont('.msg-assistant .md p','Chakra Petch');
      await expectFont('.msg-user .bubble','Chakra Petch');
      await expectFont('.md-code pre code','Share Tech Mono');
      await expectFont('.msg-time','Share Tech Mono');
      assert.equal(await code.locator('.md-code-wrap').getAttribute('aria-pressed'),'true');
      assert.equal(await code.locator('.tk-k').first().evaluate(el=>getComputedStyle(el).color),'rgb(126, 245, 171)');
      assert.equal(await code.locator('.tk-s').first().evaluate(el=>getComputedStyle(el).color),'rgb(237, 218, 153)');
      await shot('oracle-matrix-code');
      await page.setViewportSize({width:320,height:640});
      await rain.waitFor({state:'hidden'});
      assert(await code.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
      await shot('oracle-matrix-code-compact');
      // Exercise wrap and scroll with a single long identifier, including after the fonts settle.
      await code.locator('pre code').evaluate(el=>el.append('\n'+'veryLongIdentifier'.repeat(10)));
      const fits=()=>code.locator('pre').evaluate(el=>el.scrollWidth<=el.clientWidth+1);
      assert(await fits(),'Wrapped code fits at 320 px');
      await code.locator('.md-code-wrap').click();
      assert(!await fits(),'Unwrapped code scrolls inside its code block');
      await code.locator('.md-code-wrap').click();
      assert(await fits(),'Wrapping restored');
      await page.setViewportSize({width:390,height:844});
      await page.goto('http://127.0.0.1:18484/device.html');
      await page.locator('#pair').waitFor();
      await expectFont('#heading','Chakra Petch');
      await expectFont('#device','Share Tech Mono');
      await page.evaluate(()=>document.fonts.ready);
      assert(await page.evaluate(()=>[...document.fonts].filter(face=>face.status==='loaded').length===3));
      assert.equal(await page.locator('html').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(3, 7, 5)');
      assert.equal(await page.locator('meta[name="theme-color"]').getAttribute('content'),'#030705');
      await shot('oracle-device');
      Object.assign(device,{state:'paired',busy:false,minutes:30,note:'',messages:[
        {role:'user',content:'How many days are in a leap year?'},
        {role:'assistant',content:'366 days. February gets an extra day.'}
      ]});
      await page.locator('#refresh').click();
      await page.locator('.mine').waitFor();
      await expectFont('.mine p','Chakra Petch');
      await expectFont('#draft','Chakra Petch');
      await expectFont('#count','Share Tech Mono');
      assert.equal(await page.locator('.mine').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(22, 59, 37)');
      await shot('oracle-device-chat');
      await page.setViewportSize({width:320,height:568});
      await page.locator('#draft').fill('Test'.repeat(50));
      assert(await page.evaluate(()=>['header','.tools','form','.foot'].every(selector=>{
        const el=document.querySelector(selector);
        return el.scrollWidth<=el.clientWidth+1;
      })),'Phone chat controls fit beside a long draft');
      // Borrowing uses only the saved pairings. No discovery, login, or real helpers.
      await page.setViewportSize({width:1366,height:860});
      await page.goto('http://127.0.0.1:18484/#/settings/general');
      await page.getByRole('tab',{name:'Machines'}).click();
      const panel=page.locator('.machines-page');
      const opt=panel.getByRole('switch',{name:'Use trusted helpers'});
      const save=panel.getByRole('button',{name:'Save changes'});
      const refresh=panel.getByRole('button',{name:'Refresh'});
      const notice=panel.locator('.machine-notice');
      const policy=(name,choice)=>panel.getByRole('radiogroup',{name}).getByRole('radio',{name:choice});
      await opt.waitFor();
      assert.equal(machineReads,1);
      assert.equal(refreshes,0);
      assert(await policy('When busy','Same model').isDisabled());
      assert(await save.isDisabled());
      await panel.locator('summary').click();
      await panel.getByText(/Show pairing code/).waitFor();
      await panel.locator('summary').click();
      await shot('oracle-machines-off');
      await opt.press('Space');
      await policy('When busy','Same model').click();
      await policy('Share memory','Auto').click();
      await panel.getByRole('checkbox',{name:'Allow Graphics computer'}).uncheck();
      assert(await refresh.isDisabled());
      await save.click();
      const consent=page.getByRole('alertdialog');
      await consent.getByText(/attached pictures/).waitFor();
      await consent.getByRole('button',{name:'Cancel'}).click();
      assert.equal(writes.length,0);
      assert.equal(refreshes,0);
      const oldReads=modelReads;
      await save.click();
      const freshModels=page.waitForResponse(r=>r.url().endsWith('/api/models'));
      await consent.getByRole('button',{name:'Allow and save'}).click();
      await notice.filter({hasText:'saved'}).waitFor();
      await freshModels;
      assert.deepEqual(writes,[{version:1,enabled:true,mode:'same',pool:'auto',disabled:['b2','c3']}]);
      assert(modelReads>oldReads);
      machines.helpers[1].busy=true;
      machines.active=['Studio Mac'];
      await refresh.click();
      await notice.filter({hasText:'refreshed'}).waitFor();
      assert.equal(refreshes,1);
      await panel.getByText(/In use: Studio Mac/).waitFor();
      await panel.getByText(/1 model.*12.0 GB/).waitFor();
      await panel.evaluate(el=>el.parentElement.scrollTop=0);
      await shot('oracle-machines');
      failRefresh=true;
      await refresh.click();
      await notice.filter({hasText:'Helper check failed'}).waitFor();
      assert(await refresh.isEnabled());
      assert(await panel.getByRole('checkbox',{name:'Allow Studio Mac'}).isChecked());
      failRefresh=false;
      await opt.click();
      await panel.getByRole('button',{name:'Undo'}).click();
      assert.equal(await opt.getAttribute('aria-checked'),'true');
      assert.equal(writes.length,1);
      for(const width of [320,390,900,1366]){
        await page.setViewportSize({width,height:760});
        if(width===320){
          await policy('When busy','Any ready model').scrollIntoViewIfNeeded();
          await shot('oracle-machines-phone');
        }
        assert.deepEqual(await panel.evaluate(el=>[el.closest('.settings-page'),...el.querySelectorAll('.segmented,.machine-foot,.machine-row')]
          .filter(node=>node.scrollWidth>node.clientWidth+1).map(node=>[node.className,node.scrollWidth,node.clientWidth])),[],
          'Borrowing controls fit at '+width);
      }
      await policy('When busy','Same model').press('ArrowRight');
      await policy('Share memory','All eligible').click();
      machines.version++;
      machines.rpcSupported=false;
      await save.click();
      await consent.getByRole('button',{name:'Allow and save'}).click();
      await notice.filter({hasText:'changed elsewhere'}).waitFor();
      assert.equal(writes.length,2);
      assert.equal(writes.at(-1).mode,'any');
      assert.equal(writes.at(-1).pool,'all');
      await panel.getByRole('button',{name:'Reload'}).click();
      await consent.getByRole('button',{name:'Reload'}).click();
      await panel.getByText(/does not support memory sharing/).waitFor();
      assert(await policy('Share memory','Auto').isDisabled());
      assert.equal(await policy('Share memory','Off').getAttribute('tabindex'),'0');
      await policy('Share memory','Off').click();
      await policy('When busy','Off').click();
      await save.click();
      await notice.filter({hasText:'saved'}).waitFor();
      assert.equal(machines.enabled,true);
      assert.equal(machines.mode,'off');
      assert.equal(machines.pool,'off');
      await page.keyboard.press('Escape');
      await panel.waitFor({state:'hidden'});
      const picker=page.locator('.composer-bar .model-btn').first();
      await picker.click();
      await page.locator('.mp-heading',{hasText:'Studio Mac'}).waitFor();
      const chosen=page.waitForResponse(r=>r.url().endsWith('/api/models/select'));
      await page.locator('.mp-row',{hasText:'Studio model'}).click();
      await chosen;
      await page.reload();
      await picker.click();
      assert(await page.getByRole('menuitem',{name:'Reload model'}).isDisabled());
      assert(await page.getByRole('menuitem',{name:/Unload model/}).isDisabled());
      await page.keyboard.press('Escape');
      await page.evaluate(()=>location.hash='#/settings/models');
      await page.locator('[data-model="remote@a1"]').click();
      await page.getByText(/To change its settings/).waitFor();
      assert.equal(await page.locator('.settings-page button:has-text("Save")').count(),0);
      localClient=false;
      const before=machineReads;
      await page.goto('http://127.0.0.1:18484/index.html#/settings/machines');
      await page.getByRole('tab',{name:'General'}).waitFor();
      assert.equal(await page.getByRole('tab',{name:'Machines'}).count(),0);
      assert.equal(machineReads,before);
      assert.deepEqual(errors, []);
      console.log('Passed local fonts, themes, motion, slash tools, search, compact and wide layouts, code wrapping, device chat, helper opt-in, stale and failed updates, and remote model selection.');
    } catch(error) {
      console.error('Page errors', errors, (await page.locator('body').innerText()).slice(0,320));
      throw error;
    }
  } finally { await browser.close(); }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
