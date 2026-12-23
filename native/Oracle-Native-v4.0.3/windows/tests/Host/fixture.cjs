// Local, temporary read-only desktop shell fixture. No persistence or external requests.
'use strict';
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
// The installed Windows layout keeps the 3.x web assets beside the versioned
// source folder. A repository checkout has them in the top-level oracle tree.
const root = [
  path.resolve(__dirname, '../../../../_internal/oracle/web'),
  path.resolve(__dirname, '../../../../../oracle/web')
].find(dir => fs.existsSync(path.join(dir, 'index.html')) && fs.existsSync(path.join(dir, 'assets/app.js')));
if (!root) throw Error('Oracle web assets missing. Use an installed 3.x workspace or a full source checkout.');
const port = 19483, host = '127.0.0.1', address = host + ':' + port;
const types = {'.html':'text/html', '.js':'text/javascript', '.css':'text/css',
  '.png':'image/png', '.svg':'image/svg+xml', '.webmanifest':'application/manifest+json'};
const assets = new Map();
function index(dir, prefix) {
  for (const file of fs.readdirSync(dir, {withFileTypes:true})) {
    const full = path.join(dir, file.name), url = prefix + '/' + file.name;
    if (file.isDirectory()) index(full, url);
    if (!file.isFile()) continue;
    const type = types[path.extname(file.name)];
    if (type) assets.set(url, [type, fs.readFileSync(full)]);
  }
}
index(root, '');
if (!assets.has('/index.html')) throw Error('Unexpected web asset inventory.');
assets.set('/', assets.get('/index.html'));
const version='3.6.0', date=new Date().toISOString();
const model = {id:'preview', name:'Preview model', state:'loaded', vision:true, tools:true, contextSize:32768, loaded:true};
const status = {app:{name:'Oracle',version,os:'win32'},engine:{state:'ready'},server:{state:'running'},
  ready:true, model, downloads:[], remote:{state:'off'}, hardware:{text:'Local UI preview'},
  screen:{enabled:true,active:false,available:'',checked:true,model:'pass',armed:[]},
  features:['screen','projects','artifacts','tools','effort','messages','council','monitor','folders','memory'], firstRun:false};
const monitor = {machines:[{id:'fixture',self:true,name:'Sample PC',state:'ok',
  live:{ram:{usedBytes:12*1024**3,totalBytes:32*1024**3},cpu:{percent:14},models:{loaded:[model]}}}]};
const chat = {id:'0000000000000001', title:'Preview conversation',createdAt:date,updatedAt:date};
const messages = [
  {id:'0000000000000002', role:'user',createdAt:date, content:'What can I test in this window?'},
  {id:'0000000000000003', role:'assistant',createdAt:date,modelName:model.name,
    content:'You can inspect the **Oracle workspace**, open settings, and switch between chats. This local preview uses sample data and does not run a model.'}
];
const api = new Map(Object.entries({
  '/api/ping':{app:'oracle',version}, '/api/auth':{authenticated:true,local:true,device:null,pairingRequired:false},
  '/api/settings':{digitalRain:true,rainStrength:'quiet',userName:'',webSearch:true},
  '/api/status':status, '/api/models':{current:model.id,models:[model]}, '/api/chats':[chat],
  ['/api/chats/'+chat.id]:{...chat,messages}, '/api/projects':[], '/api/artifacts':[],
  '/api/engine':status.engine,'/api/remote':status.remote,'/api/machines':{enabled:false,helpers:[]},
  '/api/monitor':monitor,'/api/jobs':{jobs:[]},'/api/shared':{on:false},
  '/api/memory':{enabled:false,items:[]},'/api/folders':{folders:[]}
}));
const server=http.createServer((req,res)=>{
  res.setHeader('Server','Oracle');
  res.setHeader('Cache-Control','no-store');
  res.setHeader('Content-Security-Policy',"default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'");
  res.setHeader('Cross-Origin-Opener-Policy','same-origin');
  res.setHeader('X-Content-Type-Options','nosniff');
  res.setHeader('X-Frame-Options','DENY');
  function send(code, type, data) {
    const bytes=Buffer.isBuffer(data)?data:Buffer.from(JSON.stringify(data));
    res.writeHead(code,{'Content-Type':type,'Content-Length':bytes.length});
    res.end(req.method==='HEAD'?undefined:bytes);
  }
  if (req.headers.host!==address || (req.headers.origin && req.headers.origin!=='http://'+address))
    return send(403,'application/json',{error:'Local preview only.'});
  if (req.method!=='GET' && req.method!=='HEAD')
    return send(405,'application/json',{error:'This local preview is read-only.'});
  const route=req.url.split('?',1)[0];
  if (assets.has(route)) return send(200,...assets.get(route));
  if (api.has(route)) return send(200,'application/json',api.get(route));
  if (route==='/api/events'){
    res.writeHead(200,{'Content-Type':'text/event-stream','X-Accel-Buffering':'no'});
    if (req.method==='HEAD') return res.end();
    res.write('event: status\ndata: '+JSON.stringify(status)+'\n\n');
    const timer=setInterval(()=>res.write(': ping\n\n'),15000);
    res.on('close',()=>clearInterval(timer));
    return;
  }
  send(404,'application/json',{error:'Unavailable in this preview.'});
});
server.maxConnections=32;
server.listen({host,port,exclusive:true});
setTimeout(()=>{server.close();server.closeAllConnections();process.exit(0);},20*60*1000);
