// node --disable-warning=ExperimentalWarning tools/relay-train.mjs [replica]
import {Worker} from 'node:worker_threads';
import {existsSync,readFileSync,writeFileSync,renameSync,unlinkSync,mkdirSync,readdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {startEconomy} from '../lib/brick-gpu.mjs';
import {version} from '../lib/study.mjs';
import {fitRelay,compareRelay} from '../lib/relay-fit.mjs';
import {fitSustain,sustained} from '../lib/relay-sustain.mjs';

// node tools/relay-train.mjs keepers 1   (two-style solo specialist)
const keepers=process.argv[2]==='keepers';
const replica=Number(process.argv[keepers?3:2]??1);
assert.ok(Number.isInteger(replica)&&replica>=1&&replica<=9);
const root=new URL('../',import.meta.url),dir=new URL('runs/desktop-lab/'+(keepers?'keepers-':'relay-')+replica+'/',root);
mkdirSync(new URL('rows/',dir),{recursive:true});
const read=f=>JSON.parse(readFileSync(f,'utf8'));
const file=k=>new URL(k+'.json',dir);
const catalog=read(new URL('client/data/styles.json',root)).filter(s=>s.status==='rules');
const joint=!keepers&&replica>=3;
const sustain=joint&&replica>=4;
const pool=joint&&replica===5;
const pooled=pool?[3,4].flatMap(n=>{
  const source=new URL('../relay-'+n+'/',dir);
  const plan=read(new URL('plan.json',source));
  assert.equal(plan.mode,'mode_multi_abyss');
  assert.equal(read(new URL('status.json',source)).phase,'done');
  for(const [key,hash] of Object.entries(plan.sources))
    assert.equal(createHash('sha256').update(readFileSync(new URL(key,root))).digest('hex'),hash);
  const rows=new URL('rows/',source);
  const training=readdirSync(rows).filter(f=>/^train-.*\.json$/.test(f)).map(f=>read(new URL(f,rows)));
  assert.ok(training.every(r=>r.phase==='train'&&!r.out.learned));
  assert.deepEqual(training.map(r=>r.seed).sort((a,b)=>a-b),read(new URL('model.json',source)).training.sourceSeeds);
  return training;
}).sort((a,b)=>a.seed-b.seed):[];
const worker=keepers?'lib/keepers-worker.mjs':joint?'lib/relay-coop-worker.mjs':replica===1?'lib/relay-worker.mjs':'lib/relay-window-worker.mjs';
const guarded=keepers&&replica>=2;
const once=keepers&&replica>=3;
const config={version,replica,workers:8,device:'cuda',model:'econ-v0.3.0',placement:'engine',mode:'mode_single_20',
  deploy:false,train:{court:80,sargon:24,assist:24,other:4},valid:{court:48,sargon:16,assist:16,other:4},
  ...(keepers?{objective:'keepers-v1',guarded,once,train:{court:96,leithanien:96,other:0},
    valid:{court:48,leithanien:48,other:0}}:{}),
  ...(joint?{mode:'mode_multi_abyss',seats:4,teammates:'legacy',clock:'estimated-M06',
    train:{court:56,sargon:8,assist:8,other:0},valid:{court:32,sargon:4,assist:4,other:0}}:{}),
  ...(sustain?{objective:'coop-two-increases-v1',train:{court:80,sargon:16,assist:16,other:0},
    valid:{court:48,sargon:8,assist:8,other:0}}:{}),
  ...(pool?{train:{sources:[3,4],openings:pooled.length,sha256:createHash('sha256').update(JSON.stringify(pooled)).digest('hex')},
    valid:{court:80,sargon:8,assist:8,other:0}}:{}),
  sources:Object.fromEntries([worker,...(keepers?['lib/keepers.mjs','lib/keepers-layout.mjs','lib/keepers-fit.mjs',
    'tools/relay-train.mjs','lib/bond-ranker.mjs','tools/train_silver_six.py','tools/train_lineup.py']:[]),
    ...(sustain?['lib/relay-sustain.mjs']:[]),...(joint?['lib/relay-coop.mjs']:[]),...(replica===1||keepers?[]:['lib/relay-window.mjs']),'lib/relay-sequence.mjs','lib/relay-fit.mjs','tools/train_relay.py',
    'lib/native-style-sim.mjs','lib/preset-policy.mjs','lib/lineup-late.mjs','lib/preset-formation.mjs',
    'lib/court-layout.mjs','client/data/styles.json'].map(k=>[k,createHash('sha256').update(readFileSync(new URL(k,root))).digest('hex')]))};
function save(k,data){
  const dest=file(k),tmp=new URL(dest.href+'.tmp');
  writeFileSync(tmp,JSON.stringify(data)+'\n');
  for(let i=0;;i++)try{return renameSync(tmp,dest);}catch(e){
    if(!['EPERM','EACCES','EBUSY'].includes(e.code)||i>=20)throw e;
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,20+i*10);
  }
}
const lock=new URL('owner.pid',dir);
if(existsSync(lock)){
  const pid=Number(readFileSync(lock,'utf8'));
  try{process.kill(pid,0);throw Error('已在训练 '+pid);}catch(e){if(e.code!=='ESRCH')throw e;}
  unlinkSync(lock);
}
writeFileSync(lock,String(process.pid),{flag:'wx'});
let gpu,games=0;
function note(phase,data={}){
  const next={phase,updated:new Date().toISOString(),pid:process.pid,games,gpu:gpu?.stats,...data};
  save('status',next);
  if(!data.done||data.done%12===0||data.done===data.total)console.log(JSON.stringify(next));
}
async function batch(phase,model=null){
  const list=[],queue=[],workers=[];
  let pairs=0,changed=0,retained=0;
  const record=(j,r)=>{
    assert.ok(r.id===j.style.id&&r.phase===phase&&j.slot===r.slot&&r.seed>=j.first&&r.seed<j.first+300);
    list.push(r);games+=r.games??Object.keys(r.out).length;
    pairs+=r.out.full.counters.pairs;
    changed+=Number(!!r.out.full.first);
    retained+=Number(r.out.full.rounds.some(x=>x.retained>=2));
  };
  for(let slot=0;slot<Math.max(...Object.values(config[phase]));slot++)for(const [i,style] of catalog.entries()){
    if(slot>=(config[phase][style.id]??config[phase].other))continue;
    const first=(keepers?1970000000:1950000000)+(replica-1)*1000000+(phase==='train'?0:500000)+i*30000+slot*300;
    const job={phase,style,slot,first,key:'rows/'+phase+'-'+style.id+'-'+slot};
    if(existsSync(file(job.key)))record(job,read(file(job.key)));else queue.push(job);
  }
  const total=list.length+queue.length;
  const update=()=>note(phase,{done:list.length,total,pairs,changed,retained});
  update();
  try{
    const tasks=Array.from({length:Math.min(queue.length,config.workers)},(_,index)=>new Promise((ok,fail)=>{
      const g=gpu.options;
      const w=new Worker(new URL(worker,root),{workerData:{model,guarded,once,
        gpu:{index,modelId:g.modelId,signal:g.signal,buffer:g.buffers[index]}}});
      workers.push(w);
      let j,done=false;
      w.on('error',fail);
      w.on('exit',c=>{if(!done)fail(Error('采样线程退出 '+c));});
      w.on('message',r=>{
        try{
          if(r!=='ready'){record(j,r);save(j.key,r);update();}
          if(existsSync(new URL('pause',dir))||!(j=queue.shift())){done=true;ok();}
          else w.postMessage(j);
        }catch(e){fail(e);}
      });
    }));
    await Promise.race([Promise.all(tasks),gpu.failure]);
  }finally{await Promise.all(workers.map(w=>w.terminate()));}
  if(list.length<total)throw Error('pause');
  assert.equal(new Set(list.map(r=>r.seed)).size,total);
  return list.sort((a,b)=>a.seed-b.seed);
}
async function run(){
  if(existsSync(file('plan')))assert.deepEqual(read(file('plan')),config,'配置不一致，请启用新的批次编号');
  else save('plan',config);
  if(existsSync(file('summary'))&&read(file('status')).phase==='done')return;
  note('starting');
  gpu=startEconomy(config.workers,'desktop_econ');
  await gpu.ready;
  const train=pool?pooled:await batch('train');
  note('fit',{openings:train.length});
  const specialist=keepers?await import('../lib/keepers-fit.mjs'):null;
  const model=existsSync(file('model'))?read(file('model')):
    (keepers?specialist.fitKeepers:sustain?fitSustain:fitRelay)(train);
  assert.deepEqual(model.training.sourceSeeds,train.map(r=>r.seed));
  if(keepers)Object.assign(model,{guarded,once});
  save('model',model);
  const valid=await batch('valid',model);
  assert.equal(new Set([...train,...valid].map(r=>r.seed)).size,train.length+valid.length);
  const result=compareRelay(valid,model);
  if(keepers)specialist.checkStyles(result,train,valid,model);
  if(pool)result.reusedTrain=train.length;
  if(sustain){
    result.sustained=valid.filter(t=>sustained(t.out.learned)).length;
    result.sustainedBoth=valid.filter(t=>t.out.learned.both&&sustained(t.out.learned)).length;
    result.seatLoss=valid.filter(t=>t.out.base.alive&&!t.out.learned.alive).length;
    result.pass=result.pass&&result.sustainedBoth>0&&result.seatLoss===0;
  }
  save('summary',{...result,games,train:train.length,examples:model.training.rows,valid:valid.length});
  note('done',{pass:result.pass,examples:model.training.rows,openings:(pool?0:train.length)+valid.length,deployed:false});
}
try{await run();}
catch(e){if(e.message==='pause')note('paused');else{note('failed',{message:e.message});throw e;}}
finally{gpu?.close();unlinkSync(lock);}
