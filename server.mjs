import { createServer } from 'node:http';
import { Worker } from 'node:worker_threads';
import { execFile } from 'node:child_process';
import { readFileSync, existsSync, mkdirSync, writeFileSync, renameSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { randomUUID } from 'node:crypto';
import { join } from 'node:path';
import { validate, openers, version, rank, describe } from './lib/study.mjs';
import { installedModels, startPlacement } from './lib/models.mjs';
import { createFieldStore } from './lib/field-store.mjs';
import { createLiveStatus } from './lib/live-status.mjs';
import { createLadderStatus } from './lib/ladder-status.mjs';
import { fieldAdvice } from './lib/field-q.mjs';
import { createLearningTask } from './lib/learning-task.mjs';
import { promisify } from 'node:util';

const root = fileURLToPath(new URL('.', import.meta.url));
const storage = join(root,'runs');
const field = createFieldStore(root);
const liveStatus = createLiveStatus(root);
const ladderStatus = createLadderStatus(root);
const training = createLearningTask(root);
const execute=promisify(execFile);
let capturing=false;
async function sample(train=false){
  if(capturing) throw Error('已有采样或训练正在进行');
  const exe=join(root,'.runtime/vision-env/Scripts/python.exe');
  if(!existsSync(exe)) throw Error('未安装实机识别环境，请先运行 npm run setup:field');
  capturing=true;
  try{
    const task=train?[join(root,'tools/field_learning.py')]:[join(root,'tools/field.py'),'capture'];
    const {stdout}=await execute(exe,['-X','utf8',...task],
      {cwd:root,windowsHide:true,timeout:35000,maxBuffer:64000,encoding:'utf8'});
    return JSON.parse(stdout);
  }catch(err){
    const detail=err.stderr?.trim();
    throw Error(detail && !detail.includes('\n') && detail.length<160?detail:(train?'场景训练失败，请先核对样本和本机环境':'实机采样失败，请检查 MuMu、MAA 和识别环境'));
  }finally{capturing=false;}
}
const port = Number(process.env.PORT || 8764);
if (!Number.isInteger(port) || port<1 || port>65535) throw Error('端口无效');
const host = '127.0.0.1';
const addr = host + ':' + port;
const dataFile = join(root,'.runtime/engine/data/versions/act3autochess-v3_1_1/bonds.json');
const ready = existsSync(dataFile);
const targets = ready ? Object.values(JSON.parse(readFileSync(dataFile,'utf8')))
  .filter(b=>!b.noStack).map(b=>b.name) : [];
mkdirSync(storage,{recursive:true});

const history = () => readdirSync(storage).filter(s=>/^\d{13}-[a-f0-9-]{36}\.json$/.test(s)).sort().reverse();
function available(){
  const installed=installedModels();
  return Object.keys(openers).filter(id=>!id.startsWith('alpha_') || installed.includes(id));
}
let worker, active, timer;
function save() {
  const path = join(storage,active.name);
  writeFileSync(path+'.tmp',JSON.stringify(active));
  renameSync(path+'.tmp',path);
}
function finish(status, error='') {
  clearTimeout(timer);
  const previous = worker;
  worker = undefined;
  previous?.terminate();
  Object.assign(active,{status,error,live:null,loading:false});
  if(status==='stopped' && !active.rows.length) {
    active=undefined;
    return;
  }
  save();
}
function start(config) {
  if (!ready) throw Error('请运行 python setup.py 安装网页引擎，再重启服务');
  if (worker) throw Error('已有任务正在运行');
  if (config.choices.some(id=>!available().includes(id))) throw Error('模型未安装，请运行 python setup_alpha.py');
  const placement=config.choices.includes('alpha_full') ? startPlacement() : null;
  let job;
  const token={terminate(){job?.terminate();placement?.close();}};
  worker = token;
  active = {name:Date.now()+'-'+randomUUID()+'.json', version, config,
    status:'running', rows:[], created:new Date().toISOString(), loading:Boolean(placement)};
  function watchdog() {
    clearTimeout(timer);
    timer=setTimeout(()=>finish('error','超过两分钟没有进入下一回合，任务已停止'),120000);
  }
  watchdog();
  // A stop during model startup must not launch a worker when the promise resolves.
  Promise.resolve(placement?.ready).then(placementPort=>{
    if(worker !== token) return;
    active.loading=false;
    job = new Worker(new URL('./lib/worker.mjs',import.meta.url), {workerData:{version,config,placementPort}});
    job.on('message', msg=>{
      if (worker !== token) return;
      watchdog();
      if (msg.task) active.live = msg;
      if (msg.row) {
        active.rows.push(msg.row);
        save();
      }
      if (msg.done) finish('done');
    });
    job.on('error',e=>{ if (worker === token) finish('error',e.message); });
    job.on('exit',()=>{ if (worker === token) finish('error','模拟进程意外退出'); });
  }).catch(e=>{if(worker===token) finish('error',e.message);});
}
function readRun(name) {
  if (active && (!name || name === active.name)) return active;
  name ||= history()[0];
  if (!name) return null;
  if (!history().includes(name)) throw Error('记录不存在');
  const old = JSON.parse(readFileSync(join(storage,name),'utf8'));
  if (old.status === 'running') Object.assign(old,{status:'stopped',live:null});
  return old;
}
function report(job) {
  if (!job) return null;
  const {config,rows} = job;
  const ranking = rank(config,rows);
  const chosen = ranking[0].games === config.count && (ranking[0].wins || config.choices.length===1)
    ? ranking[0].id : null;
  return {...job,ranking,chosen,verification:describe(rows.filter(r=>r.phase==='test'),config.goal)};
}

const learningDir=join(root,'.runtime/experiments/field-rl');
let learningPolicy;
function comparison(report){
  const {run,evalSeed,summary:{before,after}}=report;
  const differences=report.after.map((row,i)=>{
    if(row.seed!==report.before[i]?.seed) throw Error('配对种子不一致');
    return row.layers-report.before[i].layers;
  });
  return {run,evalSeed,before,after,higher:differences.filter(n=>n>0).length,
    same:differences.filter(n=>n===0).length,lower:differences.filter(n=>n<0).length,
    meanDelta:differences.reduce((a,b)=>a+b,0)/differences.length};
}
function readLearning(params){
  const state={round:Number(params.get('round')??1),hp:Number(params.get('hp')??24),
    shop:Number(params.get('shop')??1),canUpgrade:params.get('canUpgrade')==='1',
    canBuyDuplicate:params.get('canBuyDuplicate')==='1',canTransform:params.get('canTransform')==='1'};
  // Pin state queries to the report shown on the page, even during another training job.
  const pinned=params.get('run');
  if(pinned&&learningPolicy?.run===pinned)
    return {ready:true,run:pinned,advice:fieldAdvice(learningPolicy,state)};
  const latest=join(learningDir,'latest.json');
  if(!existsSync(latest)) return {ready:false};
  const report=JSON.parse(readFileSync(latest,'utf8'));
  if(report.version!==version) throw Error('策略与本地引擎版本不一致，请重新训练');
  const advice=fieldAdvice(report,state);
  const {run,source,base,seed,updates,totalAbsoluteUpdate,selected,summary:{train}}=report;
  if(pinned&&pinned!==run) throw Error('训练记录已更新，请刷新结果');
  learningPolicy={...report,train:[],before:[],after:[]};
  if(pinned) return {ready:true,run,advice};
  // Only a completed, frozen evaluation of this exact policy counts as a holdout.
  const used=new Set([...report.train,...report.before].map(row=>row.seed));
  let verification=null;
  for(const name of readdirSync(learningDir).filter(n=>/^\d{13}\.json$/.test(n)&&n>run+'.json').sort().reverse()){
    let v;
    try{v=JSON.parse(readFileSync(join(learningDir,name),'utf8'));}catch{continue;}
    if(v.format==='field-q-verification'&&v.status==='done'&&v.sourceRun===run&&v.version===version&&
      v.base===base&&v.selected===selected&&v.updates===0&&JSON.stringify(v.q)===JSON.stringify(report.q)&&
      v.before.length>0&&v.before.length===v.after.length&&v.before.every(row=>!used.has(row.seed))){
      verification=v;
      break;
    }
  }
  const best=verification?.[selected].reduce((a,b)=>a.layers>=b.layers?a:b);
  const trace=best?{seed:best.seed,win:best.win,passed:best.passed,layers:best.layers,hidden:best.hiddenCleared,
    steps:best.steps.map(({round,action,hp,hpAfter,gold,shop,shopAfter,layersAfter,events})=>
      ({round,action,hp,hpAfter,gold,shop,shopAfter,layersAfter,events}))}:null;
  return {ready:true,run,source,base,version,seed,updates,totalAbsoluteUpdate,selected,train,
    selection:comparison(report),holdout:verification?comparison(verification):null,trace,advice};
}

const files = new Map([
  ['/learning.js',['web/learning.js','text/javascript']], ['/learning.css',['web/learning.css','text/css']],
  ['/learning-guide',['docs/强化学习.md','text/plain']],
  ['/field.js',['web/field.js','text/javascript']], ['/field.css',['web/field.css','text/css']],
  ['/', ['web/index.html','text/html']], ['/app.js',['web/app.js','text/javascript']],
  ['/style.css',['web/style.css','text/css']], ['/guides',['docs/攻略清单.md','text/plain']],
  ['/references',['docs/自动化与训练.md','text/plain']], ['/plan',['docs/执行计划.md','text/plain']]
]);
const server = createServer(async(req,res)=>{
  res.setHeader('Cache-Control','no-store');
  res.setHeader('Cross-Origin-Resource-Policy','same-origin');
  res.setHeader('X-Content-Type-Options','nosniff');
  res.setHeader('Content-Security-Policy',"default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'");
  const json = (body,code=200)=>{
    res.writeHead(code,{'Content-Type':'application/json; charset=utf-8'});
    res.end(JSON.stringify(body));
  };
  try {
    if(req.headers.host !== addr) return json({error:'请用本机地址访问'},403);
    const url = new URL(req.url,'http://'+addr);
    const path = url.pathname;
    if (req.method === 'GET') {
      if(path==='/api/learning/task') return json(training.status());
      if(path==='/api/learning') return json(readLearning(url.searchParams));
      if(path==='/api/field') return json(field.list());
      if(path==='/api/field/live') return json({...liveStatus(),ladder:ladderStatus()});
      if(path==='/api/field/frame'){
        const data=field.png(url.searchParams.get('id'));
        res.writeHead(200,{'Content-Type':'image/png'});
        return res.end(data);
      }
      if (path === '/favicon.ico') { res.writeHead(204); return res.end(); }
      if (path === '/api/init') return json({ready,targets,openers,version,available:available()});
      if (path === '/api/runs') return json({names:history(),running:worker ? active.name : null});
      if (path === '/api/run') return json(report(readRun(url.searchParams.get('name'))));
      if (files.has(path)) {
        const [name,type] = files.get(path);
        const data=readFileSync(join(root,name));
        res.writeHead(200,{'Content-Type':type+'; charset=utf-8'});
        return res.end(data);
      }
    }
    if(req.method === 'POST' && ['/api/start','/api/stop','/api/learning/start','/api/field/capture','/api/field/label','/api/field/train'].includes(path)){
      if (req.headers.origin !== 'http://'+addr || req.headers['content-type'] !== 'application/json')
        return json({error:'仅允许来自本地页面的请求'},403);
      let body = '';
      req.setEncoding('utf8');
      for await(const chunk of req){
        body+=chunk;
        if(body.length > 4096) return json({error:'参数过长'},413);
      }
      const input=JSON.parse(body);
      if(path==='/api/learning/start'){
        if(!ready || !available().includes('alpha_full')) throw Error('请先安装本地模拟引擎和 AlphaArk 经济、站位模型');
        if(worker||training.running()) return json({error:'本地模拟或训练任务正在运行'},409);
        return json(training.start(input),202);
      }
      if(path==='/api/start'&&training.running()) return json({error:'强化学习正在运行，请等待完成'},409);
      if(path==='/api/field/label') return json(field.label(input));
      if(path==='/api/field/capture' || path==='/api/field/train'){
        if(!input || Array.isArray(input) || typeof input!=='object' || Object.keys(input).length) throw Error('采集不接受操作参数');
        if(path==='/api/field/train'){
          if(!field.list().labeled) throw Error('请先核对至少两种场景');
          const model=await sample(true);
          return json({...field.list(),model});
        }
        await sample();
        return json(field.list());
      }
      if(path === '/api/start') start(validate(input,targets));
      else if (worker && input.name === active.name) finish('stopped');
      return json(report(readRun()));
    }
    json({error:'找不到该页面'},404);
  } catch(e){json({error:e.message},400);}
});
const launch = () => {
  console.log('Ark-Auto  http://'+addr);
  if(process.platform==='win32' && process.argv.includes('--open')){
    execFile('rundll32.exe',['url.dll,FileProtocolHandler','http://'+addr],{windowsHide:true});
  }
};
server.on('error', async err=>{
  if(err.code==='EADDRINUSE' && process.argv.includes('--open')){
    const running=await fetch('http://'+addr+'/api/init',{signal:AbortSignal.timeout(1500)})
      .then(r=>r.json()).catch(()=>null);
    if(running?.version===version && running?.openers) return launch();
  }
  console.error(err.message);
  process.exitCode=1;
});
server.listen(port,host,launch);
