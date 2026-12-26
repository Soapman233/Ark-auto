// Four stages, no live device and no replacement of a released executable.
import assert from 'node:assert/strict';
import {existsSync,mkdirSync,readFileSync,readdirSync,renameSync,statSync,unlinkSync,writeFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {Worker} from 'node:worker_threads';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {startEconomy} from '../lib/brick-gpu.mjs';
import {version} from '../lib/study.mjs';
import {styles,stages} from '../lib/lineup-policy.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const load=f=>JSON.parse(readFileSync(f,'utf8').replace(/^\uFEFF/,''));
const hash=f=>createHash('sha256').update(readFileSync(join(root,f))).digest('hex');
const replica=Number(process.argv[2]??1);
assert.ok(Number.isInteger(replica)&&replica>=1&&replica<=9);
const dir=join(root,'runs/desktop-lab/lineup-'+replica);
mkdirSync(join(dir,'rows'),{recursive:true});
const file=k=>join(dir,k+'.json');
const save=(key,value)=>{
  const f=file(key);
  writeFileSync(f+'.tmp',JSON.stringify(value)+'\n');
  // A Windows viewer or indexer may briefly hold the old status file.
  for(let attempt=0;;attempt++){
    try{renameSync(f+'.tmp',f);return;}
    catch(e){
      if(!['EACCES','EBUSY','EPERM'].includes(e.code)||attempt>=20)throw e;
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,Math.min(250,10*(attempt+1)));
    }
  }
};
const missing=key=>!existsSync(file(key)),read=key=>load(file(key));
const catalog=load(join(root,'client/data/styles.json'));
const active=catalog.filter(s=>s.status==='rules');
assert.deepEqual(active.map(s=>s.id),styles);
const folder=join(process.env.LOCALAPPDATA,'ArkAuto/packs');
const path=readdirSync(folder).map(f=>join(folder,f,'runs/desktop/training-candidates.json'))
  .filter(existsSync).sort((a,b)=>statSync(b).mtimeMs-statSync(a).mtimeMs)[0];
assert.ok(path,'未找到桌面训练计划');
const plan=load(path);
assert.deepEqual(plan.map(x=>x.id).sort(),catalog.map(x=>x.id).sort(),'本轮需匹配已选的完整预选目录');
for(const s of plan){
  const ref=catalog.find(t=>t.id===s.id);
  assert.equal(s.version,version);
  for(const k of ['core','flex','main','commander','support','status'])assert.deepEqual(s[k],ref[k]);
}
const workers=8;
const hashes=list=>Object.fromEntries(list.map(f=>[f,hash(f)]));
const config={replica,version,device:'cuda',workers,train:24,dev:12,test:16,openSlots:4,
  model:'econ-v0.3.0',placement:'engine',mode:'mode_single_20',deployment:false,
  ids:styles,skipped:plan.filter(s=>s.status!=='rules').map(s=>s.id),
  source:hashes(['client/data/styles.json','tools/desktop_policy.py','lib/models.mjs','lib/brick-econ.py',
    'lib/brick-gpu.mjs','lib/brick-econ-client.mjs','lib/native-style-sim.mjs','lib/preset-policy.mjs',
    'lib/preset-formation.mjs','lib/lineup-policy.mjs','lib/lineup-worker.mjs','lib/lineup-build.mjs','lib/lineup-late.mjs'])};
const pin=(key,obj)=>{if(missing(key))save(key,obj);else assert.deepEqual(read(key),obj,'运行配置变化 '+key);};
const lock=join(dir,'owner.pid');
if(existsSync(lock)){
  const pid=Number(readFileSync(lock,'utf8'));
  try{process.kill(pid,0);throw Error('该批次正在运行 '+pid);}
  catch(e){if(e.code!=='ESRCH')throw e;}
  unlinkSync(lock);
}
writeFileSync(lock,String(process.pid),{flag:'wx'});
let gpu,completed=0,games=0;
const progress=(phase,more={})=>{
  const status={phase,updated:new Date().toISOString(),pid:process.pid,replica,completed,games,
    device:config.device,gpu:gpu?.stats,...more};
  save('status',status);
  if(!more.done||more.done%13===0)console.log(JSON.stringify(status));
};
function jobFor(phase,slot,index){
  const part=['train','dev','test'].indexOf(phase);
  const first=1880000000+(replica-1)*1000000+part*300000+index*20000+slot*250;
  return {phase,style:active[index],slot,first,openPool:phase==='test'&&slot>=config.test-config.openSlots,
    key:'rows/'+phase+'-'+styles[index]+'-'+slot};
}
async function sample(phase,models={}){
  const rows=[],pending=[],pool=[],events={build:0,hold:0,stack:0};
  const total=config[phase]*active.length;
  function record(job,row){
    assert.ok(row.id===job.style.id&&row.phase===phase&&row.slot===job.slot&&row.openPool===job.openPool&&
      row.seed>=job.first&&row.seed<job.first+250&&row.seed===job.first+row.skipped);
    assert.equal(row.out.base.opening.band,job.style.commander);
    for(const s of stages)if(row.out.base.events[s])events[s]++;
    rows.push(row);games+=Object.keys(row.out).length;completed++;
  }
  for(let slot=0;slot<config[phase];slot++)for(let i=0;i<active.length;i++){
    const j=jobFor(phase,slot,i);
    if(missing(j.key))pending.push(j);
    else record(j,read(j.key));
  }
  const update=()=>progress(phase,{done:rows.length,total,events});
  update();
  try{
    const promises=Array.from({length:Math.min(pending.length,workers)},(_,index)=>new Promise((ok,fail)=>{
      const slot={index,buffer:gpu.options.buffers[index],signal:gpu.options.signal,modelId:gpu.options.modelId};
      const w=new Worker(new URL('../lib/lineup-worker.mjs',import.meta.url),{workerData:{models,gpu:slot}});
      pool.push(w);
      let job,done=false;
      w.on('error',fail);
      w.on('exit',code=>{if(!done)fail(Error('采样进程退出 '+code));});
      w.on('message',result=>{
        try{
          if(result!=='ready'){record(job,result);save(job.key,result);update();}
          if(existsSync(join(dir,'pause'))||!(job=pending.shift())){done=true;ok();}
          else w.postMessage(job);
        }catch(e){fail(e);}
      });
    }));
    await Promise.race([Promise.all(promises),gpu.failure]);
    if(existsSync(join(dir,'pause')))throw Error('pause');
  }finally{await Promise.all(pool.map(w=>w.terminate()));}
  assert.equal(rows.length,total);
  return rows.sort((a,b)=>a.seed-b.seed);
}

async function run(){
  pin('plan',config);
  if(!missing('status')&&read('status').phase==='done'){
    console.log('此批次已完成，保留独立验收结果。');return;
  }
  progress('starting');
  gpu=startEconomy(workers,'desktop_econ');
  await gpu.ready;
  const train=await sample('train'),dev=await sample('dev');
  const {fitStages,evaluate}=await import('../lib/lineup-fit.mjs');
  pin('trainer',hashes(['lib/lineup-fit.mjs','tools/train_lineup.py','tools/train_silver_six.py']));
  const models=fitStages(train,dev,{progress,save,read,missing});
  const test=await sample('test',models);
  assert.equal(new Set([...train,...dev,...test].map(x=>x.seed)).size,completed);
  const {summary,handoff}=evaluate(test,models);
  save('results',{...summary,completed,games});
  save('handoff',handoff);
  gpu.close();
  progress('client');
  const result=spawnSync(process.execPath,['tools/lineup-accept.mjs',dir],{
    cwd:root,windowsHide:true,encoding:'utf8',timeout:180000,maxBuffer:4*1024*1024});
  if(result.error)throw result.error;
  assert.equal(result.status,0,result.stderr.slice(-900)||result.stdout.slice(-900));
  assert.ok(read('client').ok,'客户端离线验收未通过');
  progress('done',{selected:handoff.selected,eligible:handoff.eligible,deployed:false,client:true});
}
try{await run();}
catch(e){
  if(e.message==='pause')progress('paused');
  else{progress('failed',{message:e.message});throw e;}
}finally{gpu?.close();unlinkSync(lock);}
