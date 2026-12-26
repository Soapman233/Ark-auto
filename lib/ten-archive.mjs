import assert from 'node:assert/strict';
import {read,save,exists,frozen} from './silver-archive.mjs';
import {options8,get as eight} from './eight-archive.mjs';
import {sampleBatch} from './seven-pool.mjs';
import {version} from './study.mjs';
import {firstChoice} from './ten-choice.mjs';
import {history9,get as nine} from './nine-archive.mjs';
const home='../court-10/';
export const get=k=>read(home+k),put=(k,v)=>save(home+k,v),has=k=>exists(home+k),freeze=(k,v)=>frozen(home+k,v);
export const options10=(model,cache=true)=>({...options8(eight('policy'),cache),ten:{model}});
export function history10(){
  const h=history9();
  for(const prefix of ['','confirm/','transfer/'])for(const j of nine(prefix+'holdout/config').jobs){
    const b=nine(prefix+'holdout/'+j.seed).results.base;
    assert.ok(!h.has(j.seed));
    h.set(j.seed,{baseline:b.alternative,group:'ninth'});
  }
  assert.equal(h.size,3248);
  return h;
}
export function verify(j,pair,model){
  const {seed,results}=pair,base=results.base;
  assert.equal(j.seed,seed);
  const events=base.points.ten;
  if(model)assert.equal(!!results.model,!!firstChoice(model,events));
  else assert.deepEqual(Object.keys(results),j.plans.filter(p=>p==='base'||events[p]));
  for(const [plan,q] of Object.entries(results)){
    assert.equal(q.seed,seed);assert.equal(q.alternative.seed,seed);
    assert.equal(q.alternative.modelStats.actionFailures,0);
    assert.deepEqual(q.alternative.modelStats.placementFallbacks,[]);
    if(plan==='base')continue;
    const selected=Object.entries(q.points.ten).filter(([,e])=>e.plan);
    assert.equal(selected.length,1);
    const [[k,e]]=selected;
    assert.deepEqual(e.state,events[k].state);
    assert.equal(k,model?firstChoice(model,events):plan);
    assert.equal(k,e.plan);
    const stop=e.state.round-1;
    for(const field of ['rounds','court'])assert.deepEqual(q.alternative[field].slice(0,stop),base.alternative[field].slice(0,stop));
    for(let r=1;r<=stop;r++){
      assert.deepEqual(q.actions[r],base.actions[r]);
      assert.deepEqual(q.alternative.gains[r],base.alternative.gains[r]);
    }
  }
}
export async function run(dir,jobs,model=null){
  const options=options10(model),file=s=>dir+'/'+s;
  assert.equal(new Set(jobs.map(j=>j.seed)).size,jobs.length);
  freeze(file('config'),{version,jobs,options});
  const pending=jobs.filter(j=>!has(file(j.seed)));
  console.log(dir,'total',jobs.length,'pending',pending.length);
  if(!pending.length)return;
  let games=0;
  const start=performance.now();
  const stats=await sampleBatch(new URL('../tools/silver-conditional.mjs',import.meta.url),pending,12,(pair,i)=>{
    const j=pending[i];
    verify(j,pair,model);
    games+=Object.keys(pair.results).length;
    put(file(j.seed),pair);
  },options,{services:2,fast:true});
  const seconds=(performance.now()-start)/1000;
  put(file('timing-'+pending.length),{games,seconds,stats,seeds:pending.map(j=>j.seed)});
  console.log(dir,games,'games',seconds.toFixed(2),'seconds');
}
