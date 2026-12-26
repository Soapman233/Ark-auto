// Independent test only. Do not import this in the desktop sidecar.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,existsSync,mkdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {registerHooks} from 'node:module';
import {setPriority,constants} from 'node:os';
import {Worker,isMainThread,workerData,parentPort} from 'node:worker_threads';
import {placementHost} from '../lib/desktop-onnx.mjs';
import {ids,schema} from './desktop_alliance.mjs';
const root=new URL('../',import.meta.url),folder=new URL('runs/desktop-lab/alliance-13/sequence/',root);
const trainer=new URL('tools/train-alliance.mjs',root);
const sha=b=>createHash('sha256').update(b).digest('hex');
const modelBytes=readFileSync(new URL('client/data/alliance-13.json',root));
const model=JSON.parse(modelBytes),modelId=sha(modelBytes);
assert.equal(modelId,'ed9bdf7ddafaa003a0aba0d979d1e9955be89d27f122527082e68c65a0389f7d');
assert.deepEqual(model.schema,schema.filter(n=>n!=='gap'));
const digest=p=>sha(readFileSync(new URL(p,root)));
const fingerprint=sha(['tools/train-alliance.mjs','tools/desktop_alliance.mjs',
  'tools/desktop_squad_rules.mjs','client/data/styles.json','lib/relay-coop.mjs','lib/desktop-onnx.mjs',
  'lib/court-layout.mjs','.runtime/ark-full/ArkHarness/bridge/screen.mjs'].map(digest).join(''));
assert.equal(fingerprint,model.probe);
const probe=digest('tools/probe-alliance-sequence.mjs');
const version='native-sequence-1',mode=model.mode,band='native';
if(!isMainThread){
  // Keep the exact same runtime, action budget and seat strategies. Apply the
  // frozen 36-input weights to the first eligible action of each round,
  // at most four changes per match. No training or release gate is updated.
  globalThis.sequenceScore=x=>x.filter((_,i)=>schema[i]!=='gap').reduce((t,v,i)=>t+model.weights[i]*v,0);
  globalThis.sequenceThreshold=model.threshold;
  registerHooks({load(url,ctx,next){
    const r=next(url,ctx);
    if(url!==trainer.href)return r;
    let code=Buffer.from(r.source).toString();
    const edit=(needle,text)=>{assert.equal(code.split(needle).length,2,needle);code=code.replace(needle,text);};
    edit('let end,round=0,','const trials=[];let changes=0;let end,round=0,');
    edit('if(!first&&i===best&&stop===null){',
      'if((!first||guided&&changes<4&&trials.at(-1)?.round!==r)&&i===best&&stop===null){');
    edit('first={proposal:q.kind,','first??={proposal:q.kind,');
    edit('}else i=q.index;',[
      '}else{',
      ' const score=globalThis.sequenceScore(q.x),take=score>globalThis.sequenceThreshold;',
      ' trials.push({round:r,original:cands[i].act,action:q.action,name:q.name,score,take,x:q.x});',
      ' if(take){i=q.index;changes++;}',
      '}'].join('\n'));
    edit('return {opening,first,result:{','return {opening,first,trials,result:{');
    edit('base:base.result,guided:test?.result??null','base:base.result,guided:test?.result??null,trials:test?.trials??[]');
    return {...r,source:code};
  }});
  await import(trainer);
}else{
  const count=Number(process.argv[2]||4),concurrency=Number(process.argv[3]||4);
  assert.ok([count,concurrency].every(Number.isSafeInteger)&&count>0&&count<=100&&concurrency>=1&&concurrency<=6);
  setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
  mkdirSync(folder,{recursive:true});
  const jobs=Array.from({length:count*ids.length},(_,i)=>({style:ids[i%ids.length],start:490000000+500*i,split:'sequence'}));
  let next=0,done=0;
  const rows=[];
  function verify(row,job){
    assert.ok(row.modelId===modelId&&row.probe===probe&&row.style===job.style&&row.split==='sequence');
    assert.ok(row.seed>=job.start&&row.seed<job.start+500&&row.mode===mode&&row.band===band);
    const choices=row.trials.filter(t=>t.take);
    assert.ok(choices.length<=4&&new Set(row.trials.map(t=>t.round)).size===row.trials.length);
    if(row.guided&&!choices.length)assert.deepEqual(row.guided,row.base);
    if(row.trials.length)assert.deepEqual(row.trials[0].x,row.first.x);
    rows.push(row);
    if(++done%13===0||done<4)console.log(done,'/',jobs.length,Math.round(process.uptime()),'s');
  }
  const workers=[],hosts=[];
  try{
    await Promise.all(Array.from({length:concurrency},()=>new Promise((resolve,reject)=>{
      const host=placementHost();hosts.push(host);
      const w=new Worker(new URL(import.meta.url),{workerData:{mode,band,buffer:host.buffer}});
      workers.push(w);
      let job,file;
      const assign=()=>{
        while(next<jobs.length){
          job=jobs[next++];file=new URL(job.start+'.json',folder);
          if(!existsSync(file))return w.postMessage(job);
          verify(JSON.parse(readFileSync(file)),job);
        }
        resolve();
      };
      w.on('error',reject);
      w.on('message',m=>{
        try{
          if(m.placement)return host.post(m.placement);
          if(m==='ready')return assign();
          const row={modelId,versionTag:version,probe,...m};
          verify(row,job);
          writeFileSync(file,JSON.stringify(row)+'\n',{flag:'wx'});
          assign();
        }catch(e){reject(e);}
      });
    })));
  }finally{
    await Promise.all(workers.map(w=>w.terminate()));
    for(const h of hosts)h.close();
  }
  const summary=group=>{
    const sum=f=>group.reduce((s,r)=>s+Number(f(r)),0);
    const metrics=fn=>Object.fromEntries(['win','hidden','alive','ever','formed','formedWin','target','cores'].map(k=>
      [k,sum(r=>k==='formedWin'?fn(r).win&&fn(r).formed:fn(r)[k])]));
    return {n:group.length,candidates:sum(r=>r.trials.length),interventions:sum(r=>r.trials.filter(t=>t.take).length),
      changed:sum(r=>r.trials.some(t=>t.take)),lostWin:sum(r=>r.base.win&&r.guided&&!r.guided.win||false),
      base:metrics(r=>r.base),sequence:metrics(r=>r.guided??r.base)};
  };
  const result={mode,version,probe,modelId,offline:true,otherSeats:'legacy',actualInputs:0,
    treatment:'same native commander on both sides, up to four once-per-round changes',
    total:summary(rows),styles:ids.map(id=>({id,commander:rows.find(r=>r.style===id).opening.bands[0],
      ...summary(rows.filter(r=>r.style===id))}))};
  console.log(result.total);
  writeFileSync(new URL('result-'+count+'.json',folder),JSON.stringify(result,null,2)+'\n');
}
