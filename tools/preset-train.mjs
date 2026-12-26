// Runs entirely against the local simulator. Never modifies the installed client.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync,existsSync,mkdirSync,renameSync,unlinkSync,readdirSync,statSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {join,resolve} from 'node:path';
import {Worker} from 'node:worker_threads';
import {parseArgs} from 'node:util';
import {version} from '../lib/study.mjs';
import {definitions} from '../lib/preset-formation.mjs';
import {fit,summarize} from '../lib/preset-fit.mjs';
import {startEconomy} from '../lib/brick-gpu.mjs';

const {values:args}=parseArgs({options:{
  plan:{type:'string'},all:{type:'boolean'},cpu:{type:'boolean'},probe:{type:'boolean'},
  workers:{type:'string',default:'8'},replica:{type:'string',default:'0'},
  train:{type:'string',default:'16'},valid:{type:'string',default:'12'}
}});
const [workers,replica,train,valid]=['workers','replica','train','valid'].map(k=>Number(args[k]));
for(const [v,min,max] of [[workers,1,12],[replica,0,9],[train,1,40],[valid,1,40]]){
  assert.ok(Number.isInteger(v)&&v>=min&&v<=max,'训练参数越界');
}
const root=fileURLToPath(new URL('../',import.meta.url));
const load=file=>JSON.parse(readFileSync(file,'utf8').replace(/^\uFEFF/,''));
const hash=file=>createHash('sha256').update(readFileSync(file)).digest('hex');
const catalogPath=join(root,'client/data/styles.json'),catalog=load(catalogPath);
function clientPlan(){
  if(args.plan)return resolve(args.plan);
  const path=join(process.env.LOCALAPPDATA,'ArkAuto','packs');
  const files=readdirSync(path).map(d=>join(path,d,'runs/desktop/training-candidates.json'))
    .filter(existsSync).sort((a,b)=>statSync(b).mtimeMs-statSync(a).mtimeMs);
  assert.ok(files.length,'找不到客户端训练计划。可用 --all 选择完整目录');
  return files[0];
}
assert.ok(!args.all||!args.plan);
const selected=args.all?catalog:load(clientPlan());
assert.ok(Array.isArray(selected)&&new Set(selected.map(s=>s.id)).size===selected.length);
for(const s of selected){
  const ref=catalog.find(x=>x.id===s.id);
  if(!args.all)assert.equal(s.version,version,'训练计划版本不匹配');
  assert.ok(ref,'目录找不到 '+s.id);
  for(const k of ['core','main','support','commander','status'])assert.deepEqual(s[k],ref[k],s.id+' 训练计划与目录不一致');
}
const picked=catalog.filter(s=>selected.some(x=>x.id===s.id));
const styles=picked.filter(s=>s.status==='rules');
assert.ok(styles.length&&styles.every(s=>definitions[s.id]));
const skipped=picked.filter(s=>s.status!=='rules').map(s=>s.name);
const onGpu=!args.cpu;
const key=(args.probe?'probe-'+(onGpu?'cuda':'cpu'):'fit')+'-'+replica;
const dir=join(root,'runs/desktop-lab/presets',key);
mkdirSync(dir,{recursive:true});
const file=name=>join(dir,name+'.json');
function save(name,data){
  const tmp=file(name)+'.tmp';
  writeFileSync(tmp,JSON.stringify(data)+'\n');
  renameSync(tmp,file(name));
}
const sources=['lib/preset-worker.mjs','lib/preset-formation.mjs','lib/preset-policy.mjs','lib/preset-fit.mjs',
  'lib/native-style-sim.mjs','lib/models.mjs','lib/brick-econ.py','lib/brick-gpu.mjs','tools/desktop_policy.py','client/data/styles.json'];
const config={version,mode:'mode_single_20',model:'econ-v0.3.0',placement:'engine',deployment:false,
  device:onGpu?'cuda':'cpu',replica,train,valid,ids:styles.map(s=>s.id),skipped,
  source:Object.fromEntries(sources.map(f=>[f,hash(join(root,f))]))};
if(existsSync(file('plan')))assert.deepEqual(load(file('plan')),config,'计划已变更，请用新的 --replica');
const lock=join(dir,'owner.pid');
if(existsSync(lock)){
  const pid=Number(readFileSync(lock,'utf8'));
  try{process.kill(pid,0);throw Error('该训练正在运行 '+pid);}
  catch(e){if(e.code!=='ESRCH')throw e;}
  unlinkSync(lock);
}
writeFileSync(lock,String(process.pid),{flag:'wx'});
let service;
function status(phase,detail={}){
  const data={phase,updated:new Date().toISOString(),pid:process.pid,device:config.device,
    presets:styles.length,skipped,train,valid,gpu:service?.stats,...detail};
  save('status',data);
  if(!detail.done||detail.done%13===0||detail.done===detail.total)console.log(JSON.stringify(data));
}

async function batch(phase,count,weights){
  const jobs=[],rows=[],pending=[];
  for(let slot=0;slot<count;slot++)for(const [index,style] of styles.entries()){
    const job={style,index,slot,key:phase+'-'+style.id+'-'+slot};
    jobs.push(job);
    if(existsSync(file(job.key)))rows.push(load(file(job.key)));
    else pending.push(job);
  }
  const report=()=>status(phase,{done:rows.length,total:jobs.length});
  report();
  const active=[];
  try{
    const tasks=Array.from({length:Math.min(workers,pending.length)},(_,index)=>new Promise((ok,fail)=>{
      const gpu=service?{buffer:service.options.buffers[index],index,signal:service.options.signal,
        modelId:service.options.modelId}:null;
      const worker=new Worker(new URL('../lib/preset-worker.mjs',import.meta.url),{
        workerData:{phase,weights,gpu,replica}});
      active.push(worker);
      let task,done=false;
      worker.on('error',fail);
      worker.on('exit',code=>{if(!done)fail(Error('训练线程意外退出 '+code));});
      worker.on('message',row=>{
        try{
          if(row!=='ready'){
            assert.ok(row.id===task.style.id&&row.slot===task.slot&&row.phase===phase);
            save(task.key,row);
            rows.push(row);report();
          }
          task=pending.shift();
          if(task)worker.postMessage(task);
          else{done=true;ok();}
        }catch(e){fail(e);}
      });
    }));
    await Promise.race([Promise.all(tasks),...(service?[service.failure]:[])]);
  }finally{await Promise.all(active.map(w=>w.terminate()));}
  assert.equal(rows.length,jobs.length);
  assert.equal(new Set(rows.map(x=>x.seed)).size,rows.length);
  return rows.sort((a,b)=>a.seed-b.seed);
}

function compare(rows){
  const variants=Object.keys(rows[0].out);
  const stats=rs=>Object.fromEntries(variants.map(k=>[k,summarize(rs.map(r=>r.out[k]))]));
  const outcome=rows[0].phase==='valid'?'learned':'guided';
  const matched=rs=>{
    const lost=rs.filter(({out:o})=>o.desktop.both&&!o[outcome].both).length;
    const gained=rs.filter(({out:o})=>!o.desktop.both&&o[outcome].both).length;
    return {...stats(rs),lost,gained};
  };
  return {overall:matched(rows),styles:styles.map(s=>({
    id:s.id,name:s.name,definition:definitions[s.id],...matched(rows.filter(r=>r.id===s.id))
  }))};
}

try{
  save('plan',config);
  status('starting');
  if(onGpu){service=startEconomy(workers,'desktop_econ');await service.ready;}
  if(args.probe){
    const rows=await batch('probe',1);
    save('summary',compare(rows));
    status('done',{games:rows.length*3});
  }else{
    const rows=await batch('train',train);
    const model=fit(rows,styles,replica);
    if(existsSync(file('gate')))assert.deepEqual(load(file('gate')),model,'冻结参数与续跑结果不符');
    save('gate',model);
    save('training',compare(rows));
    status('frozen',{examples:model.examples});
    const check=await batch('valid',valid,model);
    assert.equal(new Set([...rows,...check].map(r=>r.seed)).size,rows.length+check.length);
    const summary=compare(check);
    save('summary',{...config,...summary});
    status('done',{games:rows.length*2+check.length*3,examples:model.examples,overall:summary.overall});
  }
}catch(e){
  status('failed',{message:e.message});
  throw e;
}finally{service?.close();unlinkSync(lock);}
