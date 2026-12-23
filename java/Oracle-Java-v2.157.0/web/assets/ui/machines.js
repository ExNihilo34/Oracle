// Borrowing uses the pairings already trusted by the original Oracle installation.
// Opening this page reads the local snapshot. Only explicit actions refresh or save it.
import { api } from '../api.js';
import { h, icon, fmtBytes, switchControl, segmented } from './dom.js';
import { confirmDialog } from './overlay.js';
import { refreshModels } from './modelpicker.js';

const ENDPOINT = '/api/machines';
const whenBusy = [
  { value: 'off', label: 'Off' },
  { value: 'same', label: 'Same model' },
  { value: 'any', label: 'Any ready model' },
];
const memory = [
  { value: 'off', label: 'Off' },
  { value: 'auto', label: 'Auto' },
  { value: 'all', label: 'All eligible' },
];
const privacy = 'A remote model receives the conversation context, including attached pictures. Sharing memory sends computation data and model parts to helpers. Helpers may download a matching engine.';
const valid = data => data && Number.isSafeInteger(data.version) && typeof data.enabled === 'boolean' &&
  whenBusy.some(x=>x.value===data.mode) && memory.some(x=>x.value===data.pool) &&
  Array.isArray(data.helpers) && data.helpers.every(m=>m && typeof m.id==='string' && m.id &&
    typeof m.name==='string' && typeof m.enabled==='boolean') &&
  new Set(data.helpers.map(m=>m.id)).size===data.helpers.length;

function helperLine(helper, enabled) {
  const checked = enabled && helper.enabled;
  const state = !checked ? 'Not checked' : !helper.online ? 'Offline' :
    helper.busy ? 'Busy' : helper.ready || helper.router ? 'Ready' : 'Online';
  const details = [state];
  if (checked && helper.online) {
    if (helper.router) details.push(helper.models===1 ? '1 model' : (helper.models || 0)+' models');
    if (helper.memoryBytes>0) details.push(fmtBytes(helper.memoryBytes)+' memory');
    if (helper.ready) details.push('Memory ready');
  }
  return h('span',{class:'machine-info'},
    h('strong',{},helper.name || 'Unnamed helper'),
    h('span',{class:'machine-facts mono'},h('span',{class:'dot '+(state==='Ready'?'ok':state==='Busy'?'warn':''),'aria-hidden':'true'}),details.join(' · ')),
    helper.message ? h('span',{class:'row-desc'},helper.message) : null);
}

export function machinesPage(ctx,{row,group,pageHead}) {
  let saved, controller, pending='', disposed=false, stale=false;
  const button = (label,cls,run) => h('button',{type:'button',class:'btn btn-sm '+cls,onClick:run},label);
  const refresh = button('Refresh','btn-secondary',()=>load('refresh'));
  refresh.prepend(icon('refresh',14));
  const apply = button('Save changes','btn-primary',save);
  const undo = button('Undo','btn-ghost',()=>{ install(saved); status('Changes undone.'); refresh.focus(); });
  const reload = button('Reload','btn-secondary',async()=>{
    if (!dirty() || await confirmDialog({title:'Reload settings?',message:'This replaces your unsaved edits with the latest settings.',confirm:'Reload'}))
      load('read');
  });
  const notice = h('div',{class:'machine-notice',role:'status','aria-live':'polite',tabindex:'-1'});
  const area = h('div',{class:'machine-area'});
  const guide = h('details',{class:'machine-guide'},
    h('summary',{},'How to pair another computer'),
    h('ol',{},
      h('li',{},'Open the original Oracle on both computers. On the helper, go to Settings → Machines, turn on lending and choose Show pairing code.'),
      h('li',{},'In the original Oracle on this computer, choose Add a machine and finish pairing. Keep the helper awake with Oracle running.'),
      h('li',{},'Return here and choose Refresh. Select the helpers you trust, turn on borrowing and save.')));
  const footer = h('div',{class:'settings-foot machine-foot'},notice,reload,undo,apply);
  const page = h('div',{class:'machines-page'},pageHead('Machines'),
    h('p',{class:'page-intro'},'Use a model or extra memory from another computer paired in the original Oracle. This computer only borrows.'),guide,area,footer);
  const disabledIds = () => Array.from(area.querySelectorAll('input[type=checkbox]:not(:checked)'),el=>el.value);
  let enabled, mode, pool;
  function dirty() {
    return !!saved && (saved.enabled!==enabled || saved.mode!==mode || saved.pool!==pool ||
      JSON.stringify(disabledIds())!==JSON.stringify(saved.helpers.filter(h=>!h.enabled).map(h=>h.id)));
  }
  function status(message,error=false) {
    notice.textContent=message;
    notice.classList.toggle('failed',error);
  }
  function controls() {
    const edited=dirty();
    area.inert=!!pending || stale;
    refresh.disabled=!!pending || edited || stale;
    undo.hidden=!edited || stale;
    undo.disabled=!!pending;
    apply.hidden=!saved || stale;
    apply.disabled=!edited || !!pending;
    reload.hidden=!!saved && !stale;
    reload.disabled=!!pending;
    area.querySelectorAll('input[type=checkbox]').forEach(el=>el.disabled=!enabled);
    area.querySelectorAll('.machine-mode button').forEach(el=>el.disabled=!enabled);
    // An unsupported engine may still need to turn an existing choice off.
    area.querySelectorAll('.machine-pool button').forEach(el=>{
      el.disabled=!enabled || (!saved.rpcSupported && el.dataset.value!=='off');
      if (!saved.rpcSupported) el.tabIndex=el.disabled ? -1 : 0;
    });
  }
  function changed() {
    controls();
    status(dirty() ? 'Save or undo before refreshing.' : '');
  }
  function install(data) {
    if (!valid(data)) throw new Error('Could not read machine settings. Reload to try again.');
    saved=data; stale=false;
    ({enabled,mode,pool}=data);
    const main=switchControl(enabled,v=>{ enabled=v; changed(); },'Use trusted helpers');
    main.setAttribute('aria-describedby','borrow-disclosure');
    const busyChoice=segmented(whenBusy,mode,v=>{mode=v; changed();},{label:'When busy'});
    const poolChoice=segmented(memory,pool,v=>{pool=v; changed();},{label:'Share memory'});
    const list=data.helpers.map(machine=>{
      const allow=h('input',{type:'checkbox',value:machine.id,checked:machine.enabled,
        'aria-label':'Allow '+(machine.name || 'unnamed helper'),onChange:changed});
      return h('label',{class:'row machine-row'},allow,helperLine(machine,data.enabled));
    });
    const active=Array.isArray(data.active) ? data.active.filter(Boolean) : [];
    const note=[data.message,active.length ? 'In use: '+active.join(', ') : ''].filter(Boolean).join(' ');
    area.replaceChildren(
      group('Borrowing',[
        row({label:'Use trusted helpers',desc:'You can choose their models in the chat model list even when both automatic options are off.',control:main}),
        h('p',{class:'machine-disclosure',id:'borrow-disclosure'},privacy),
      ]),
      group('Paired helpers',list.length ? list : [row({label:'No paired helpers found',desc:'Follow the pairing steps above, then refresh this list.'})],{action:refresh,note}),
      group('Automatic use',[
        row({label:'When busy',desc:'Send a request to a helper running the same model, or allow a different ready model.',
          control:busyChoice,cls:'machine-mode wrap-control'}),
        row({label:'Share memory',desc:data.rpcSupported ?
          'Auto borrows memory only when needed. Choose All eligible to use every available helper you allow.' :
          'This engine does not support memory sharing. You can still use remote models.',
          control:poolChoice,cls:'machine-pool wrap-control'}),
      ],{note:data.tag ? 'Local engine · '+data.tag : ''}));
    controls();
  }
  async function load(action,body) {
    if (pending || disposed) return;
    pending=action;
    controls();
    status(action==='write'?'Saving…':action==='refresh'?'Checking helpers…':'Reading settings…');
    controller=new AbortController();
    const signal=controller.signal;
    const timeout=setTimeout(()=>controller.abort(),45000);
    try {
      const data=await (action==='read' ? api.get(ENDPOINT,{signal}) :
        action==='write' ? api.put(ENDPOINT,body,{signal}) : api.post(ENDPOINT+'/refresh',{},{signal}));
      if (disposed) return;
      install(data);
      status(action==='write'?'Machine settings saved.':action==='refresh'?'List refreshed.':'');
      if (action!=='read') refreshModels();
    } catch (e) {
      if (disposed) return;
      stale=stale || e.status===409 || (action==='write' && !e.status);
      status(e.status===409 ? 'Settings changed elsewhere. Reload before saving.' :
        signal.aborted ? 'The check timed out. Try again.' : e.message,true);
    } finally {
      clearTimeout(timeout);
      pending='';
      if (!disposed) {
        controls();
        // A rebuilt controls list must leave keyboard users on an available action.
        if (!reload.hidden) reload.focus({preventScroll:true});
        else if (action==='refresh') refresh.focus({preventScroll:true});
        else if (action==='write') {
          if (!apply.disabled) apply.focus({preventScroll:true});
          else notice.focus({preventScroll:true});
        }
      }
    }
  }
  async function save() {
    if (!dirty() || stale || pending) return;
    const disabled=disabledIds();
    if (enabled && (!saved.enabled || (mode!=='off' && mode!==saved.mode) || (pool!=='off' && pool!==saved.pool) ||
        saved.helpers.some(m=>!m.enabled && !disabled.includes(m.id)))) {
      if (!await confirmDialog({title:'Allow trusted helpers?',message:privacy,confirm:'Allow and save'})) return;
    }
    await load('write',{version:saved.version,enabled,mode,pool,disabled});
  }
  ctx.guard(async()=>pending!=='write' && (!dirty() || confirmDialog({
    title:'Discard machine changes?',message:'Your saved borrowing settings will stay as they are.',confirm:'Discard'})));
  ctx.cleanup(()=>{disposed=true;controller?.abort();});
  load('read');
  return page;
}
