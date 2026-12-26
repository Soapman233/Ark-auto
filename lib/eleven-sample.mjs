import assert from 'node:assert/strict';
import {options8,get as eight} from './eight-archive.mjs';
import {history10,get as ten} from './ten-archive.mjs';
import {sampleBatch} from './seven-pool.mjs';
import {version} from './study.mjs';
import {get,put,has,freeze,arms,benchmark,protocol} from './eleven-store.mjs';

export function schedule(){
  if(has('schedule'))return get('schedule');
  const pool=history10();
  for(const dir of ['holdout','sargon/test'])for(const j of ten(dir+'/config').jobs){
    assert.ok(!pool.has(j.seed));
    pool.set(j.seed,{baseline:ten(dir+'/'+j.seed).results.base.alternative});
  }
  assert.equal(pool.size,3856);
  assert.ok([...pool.keys()].every(s=>s<protocol.roundStart));
  const peak=(g,f)=>Math.max(0,...g.rounds.filter(o=>o.round>=9&&o.round<=14).map(f));
  const keys=['聚合','奥术','莱塔尼亚','远见'];
  const counts=(a,n)=>a.filter(v=>v.endsWith(n)).length;
  const rankers={
    sargon:g=>peak(g,o=>(o.bonds.萨尔贡??0)+10*counts(o.units,'鸿雪')),
    pallas:g=>peak(g,o=>{
      const p=counts(o.units,'帕拉斯');
      return p&&o.round<=13?(o.bonds.助力??0)+40*p+60*Number(o.units.includes('★帕拉斯'))+
        40*Number(counts(o.units,'迷迭香')>0)+60*Number(o.shop===5):0;
    }),
    ...Object.fromEntries(keys.map(t=>[t,g=>peak(g,o=>o.bonds[t]??0)]))
  };
  const entries=[...pool];
  const queues=Object.fromEntries(Object.entries(rankers).map(([k,f])=>[k,entries
    .map(([seed,o])=>({seed,value:f(o.baseline)})).filter(d=>d.value>0)
    .sort((a,b)=>b.value-a.value||a.seed-b.seed).map(d=>d.seed)]));
  const used=new Set(benchmark),batches=[];
  const take=(k,n,list)=>{
    let taken=0;
    while(queues[k].length&&taken<n){
      const seed=queues[k].shift();
      if(used.has(seed))continue;
      used.add(seed);list.push({seed,bucket:k});taken++;
    }
  };
  for(let i=0;i<28;i++){
    const list=[];
    take('sargon',protocol.perLine,list);
    take('pallas',protocol.perLine,list);
    for(const k of keys)take(k,protocol.perLine/keys.length,list);
    batches.push(list);
  }
  const archive={batches,source:pool.size};
  freeze('schedule',archive);
  return archive;
}
export function batch(n){
  const list=[...(schedule().batches[n]??[])];
  assert.ok(list.length<=protocol.validSize-protocol.regularPerRound);
  for(let i=0;list.length<protocol.validSize;i++){
    const s=protocol.roundStart+n*protocol.validSize+i;
    const seed=s>=benchmark[0]?s+benchmark.length:s;
    list.push({seed,bucket:'连续'});
  }
  return list.map(j=>({...j,plans:['base',...arms]}));
}
export function verify11(j,pair,model){
  const {seed,results}=pair;
  assert.equal(seed,j.seed);
  const {base,model:chosen}=results;
  if(model){
    assert.ok(chosen);
    assert.equal(!!base,Object.values(chosen.points.eleven).some(e=>e.plan));
  }else{
    assert.ok(base);
    assert.deepEqual(Object.keys(results),j.plans.filter(p=>p==='base'||base.points.eleven[p]));
  }
  for(const [p,q] of Object.entries(results)){
    const g=q.alternative;
    assert.equal(g.seed,seed);
    assert.equal(g.modelStats.actionFailures,0);
    assert.deepEqual(g.modelStats.placementFallbacks,[]);
    const selection=Object.entries(q.points.eleven).filter(([,e])=>e.plan);
    if(p==='base'||!base){assert.equal(selection.length,0);continue;}
    assert.equal(selection.length,1);
    const [[key,e]]=selection;
    assert.equal(key,e.plan);
    if(p!=='model')assert.equal(key,p);
    assert.deepEqual(e.state,base.points.eleven[key].state);
    const stop=e.state.round-1;
    for(const k of ['rounds','court'])assert.deepEqual(g[k].slice(0,stop),base.alternative[k].slice(0,stop));
    for(let r=1;r<=stop;r++){
      assert.deepEqual(q.actions[r],base.actions[r]);
      assert.deepEqual(g.gains[r],base.alternative.gains[r]);
    }
  }
}
export async function run11(dir,jobs,model=null){
  const file=s=>dir+'/'+s;
  const options={...options8(eight('policy'),!model),eleven:{model}};
  freeze(file('config'),{jobs,version,options,fast:!model});
  const pending=jobs.filter(j=>!has(file(j.seed)));
  if(!pending.length)return;
  let games=0;
  const start=performance.now();
  console.log(dir,'pending',pending.length);
  const stats=await sampleBatch(new URL('../tools/silver-conditional.mjs',import.meta.url),pending,12,(pair,i)=>{
    verify11(pending[i],pair,model);
    games+=Object.keys(pair.results).length;
    put(file(pair.seed),pair);
  },options,{services:2,fast:!model});
  const seconds=(performance.now()-start)/1000;
  put(file('time-'+pending.length),{seconds,games,stats});
  console.log(dir,games,'games',seconds.toFixed(2),'s');
}