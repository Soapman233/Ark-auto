// One invocation walks forward through disjoint batches until a plateau.
// Completed matches and frozen round checkpoints can be resumed after interruption.
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {existsSync} from 'node:fs';
import {batch,run11,verify11} from '../lib/eleven-sample.mjs';
import {get,has,put,freeze,arms,benchmark,protocol} from '../lib/eleven-store.mjs';
import {features,choose} from '../lib/eleven-control.mjs';
import {outcome11,label,review,record,plateau} from '../lib/eleven-metrics.mjs';
import {validateRanker,checkHoldout} from '../lib/bond-ranker.mjs';
const root=fileURLToPath(new URL('../',import.meta.url));
const python=fileURLToPath(new URL('../.runtime/training-cuda/'+
  (process.platform==='win32'?'Scripts/python.exe':'bin/python'),import.meta.url));
const execute=(exe,...args)=>{
  const r=spawnSync(exe,args,{cwd:root,stdio:'inherit',windowsHide:true});
  if(r.error)throw r.error;
  if(r.status!==0)throw Error('训练子进程异常 '+args.join(' '));
};
const node=name=>execute(process.execPath,'tools/eleven-'+name+'.mjs');
const file=(cycle,name)=>'cycles/'+cycle+'/'+name;
const rule=p=>'silver-eleven-v1-'+p;
const empty=()=>({format:'silver-eleven-v1',nets:{},thresholds:{},sources:{}});
const counts=a=>Object.fromEntries(arms.map(p=>[p,a.filter(d=>d.events[p]).length]));
async function collect(n){
  const dir='samples/'+n,jobs=batch(n);
  await run11(dir,jobs);
  return jobs.map(j=>{
    const pair=get(dir+'/'+j.seed);
    verify11(j,pair,null);
    const events=pair.results.base.points.eleven;
    const out={},targets=[...new Set(Object.values(events).map(e=>e.state.target))],examples={};
    for(const [p,q] of Object.entries(pair.results)){
      const g=q.alternative;
      out[p]=outcome11(g);
      if(p==='base')continue;
      const {x,target}=events[p].state;
      examples[p]={seed:j.seed,x,baseline:label(pair.results.base.alternative,target),alternative:label(g,target)};
    }
    return {seed:j.seed,bucket:j.bucket,events,out,examples,targets};
  });
}
function project(rows,before,after){
  return rows.map(({seed,out,events,targets})=>{
    const a=choose(before,events),b=choose(after,events);
    return {seed,targets,from:a,plan:b,base:out[a??'base'],chosen:out[b??'base']};
  });
}
function fit(cycle,train,excluded){
  const path=k=>file(cycle,k);
  for(const p of arms){
    const rows=train.map(d=>d.examples[p]).filter(Boolean);
    assert.ok(rows.length>=protocol.minTrain);
    freeze(path(p),{rule:rule(p),goal:protocol.goal,features:features[p],rows,seeds:rows.map(o=>o.seed)});
  }
  if(!has(path('trained'))){
    if(!existsSync(python))throw Error('缺少 training-cuda 环境');
    execute(python,'-B','-X','utf8','tools/train_eleven.py',String(cycle));
  }
  const nets={};
  for(const p of arms){
    const net=validateRanker(get(path('nets/'+p)),features[p]);
    assert.deepEqual(net.training.sourceSeeds,get(path(p)).seeds.toSorted((a,b)=>a-b));
    checkHoldout(net,excluded,rule(p),protocol.goal);
    nets[p]=net;
  }
  freeze(path('trained'),counts(train));
  return nets;
}
function candidate(train,nets,cycle){
  const m=empty();
  for(const p of arms){
    const options=[];
    for(const limit of [0,.05,.15,.3,.6,1,1.5,2,3]){
      const one={nets:{[p]:nets[p]},thresholds:{[p]:limit}};
      const rows=project(train,empty(),one);
      const result=review(rows);
      if(result.safe&&result.value>0)options.push({limit,result});
    }
    // Retain the pre-set cutoff as a diagnostic candidate if the grid
    // yields no suitable option. Promotion always checks the complete policy.
    const best=options.sort((a,b)=>b.result.value-a.result.value||b.limit-a.limit)[0];
    m.nets[p]=nets[p];
    m.thresholds[p]=best?.limit??.3;
    m.sources[p]=cycle;
  }
  return m;
}
function evaluate(train,valid,champion,challenger){
  let current=champion;
  const checks=[];
  // Freeze all thresholds before looking at this validation batch. Check
  // each branch against the actual first decision, including its overlaps.
  for(const p of arms){
    const next=structuredClone(current);
    for(const k of ['thresholds','nets','sources'])next[k][p]=challenger[k][p];
    const a=review(project(train,empty(),next)),v=review(project(valid,current,next));
    const viable=review(project(valid,empty(),next));
    const accept=a.safe&&a.value>0&&viable.safe&&v.better;
    checks.push({arm:p,accept,train:a,valid:v,againstEighth:viable});
    if(accept)current=next;
  }
  return {current,checks};
}
export async function train(){
  freeze('protocol',protocol);
  let train=[],n=0,champion=empty();
  const seen=new Set(benchmark),history=[];
  function add(rows){
    for(const row of rows){assert.ok(!seen.has(row.seed),'训练开局重复');seen.add(row.seed);}
    train.push(...rows);
  }
  while(n<2||arms.some(p=>counts(train)[p]<protocol.minTrain))add(await collect(n++));
  while(!plateau(history,protocol)){
    const cycle=history.length+1,dir=k=>file(cycle,k);
    const validSeeds=batch(n).map(j=>j.seed);
    assert.ok(validSeeds.every(s=>!seen.has(s)));
    freeze(dir('split'),{train:train.map(d=>d.seed),valid:validSeeds,sample:n});
    const nets=fit(cycle,train,[...validSeeds,...benchmark]);
    const challenger=candidate(train,nets,cycle);
    freeze(dir('candidate'),challenger);
    put('status',{stage:'validate',cycle,sample:n,train:train.length,history});
    const valid=await collect(n++);
    const {current,checks}=evaluate(train,valid,champion,challenger);
    const promoted=checks.some(c=>c.accept);
    const outcome={cycle,promoted,train:counts(train),opportunities:counts(valid),checks,
      predictions:record(project(valid,empty(),challenger)),
      selected:record(project(valid,empty(),current)),sources:current.sources};
    freeze(dir('evaluation'),outcome);
    freeze(dir('champion'),current);
    history.push(outcome);
    champion=current;
    console.log('cycle',cycle,'accepted',checks.filter(c=>c.accept).map(c=>c.arm),'coverage',outcome.opportunities);
    put('status',{stage:'advance',cycle,history});
    add(valid);
  }
  const model={...champion,version:protocol.version,rounds:history.length,development:train.map(d=>d.seed)};
  freeze('policy',model);
  freeze('history',history);
  put('status',{stage:'stable',cycle:history.length,selected:model.sources});
  return model;
}
const action=process.argv[2]??'all';
if(!['all','fit','compare'].includes(action))throw Error('请选择 all、fit 或 compare');
const model=action==='compare'?get('policy'):await train();
node('study');
if(action!=='fit'){
  assert.ok(plateau(get('history'),protocol));
  node('alpha');
  put('status',{stage:'compare',cycle:model.rounds,selected:model.sources});
  await run11('duel',benchmark.map(seed=>({seed,plans:['model','base']})),model);
  node('compare');
  node('report');
  node('missed');
  put('status',{stage:'complete',cycle:model.rounds,selected:model.sources});
}