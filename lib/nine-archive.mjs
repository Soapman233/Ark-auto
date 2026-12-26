import assert from 'node:assert/strict';
import {read,save,exists,frozen} from './silver-archive.mjs';
import {options8,history8,get as eight} from './eight-archive.mjs';
import {sampleBatch} from './seven-pool.mjs';
import {version} from './study.mjs';
import {decide} from './nine-control.mjs';
const home='../court-09/';
export const get=k=>read(home+k),put=(k,v)=>save(home+k,v),has=k=>exists(home+k),freeze=(k,v)=>frozen(home+k,v);
export const options9=(model,cache=true)=>({...options8(eight('policy'),cache),nine:{model}});
export function history9(){
  const h=history8();
  for(const dir of ['holdout','extra'])for(const j of eight(dir+'/config').jobs){
    const {base,model}=eight(dir+'/'+j.seed).results;
    assert.ok(!h.has(j.seed));
    h.set(j.seed,{baseline:(model??base).alternative,group:'eighth'});
  }
  assert.equal(h.size,2448);
  return h;
}
export function verify(j,pair,model){
  const {seed,results}=pair,base=results.base;
  assert.equal(j.seed,seed);
  const events=base.points.nine;
  const choices=Object.entries(events).map(([k,e])=>[k,model?decide(model,k,e.state).plan:null]);
  if(model)assert.equal(!!results.model,choices.some(([,p])=>p));
  else assert.deepEqual(Object.keys(results),events[j.only]?j.plans:['base']);
  for(const [plan,q] of Object.entries(results)){
    assert.equal(q.seed,seed);assert.equal(q.alternative.seed,seed);
    assert.equal(q.alternative.modelStats.actionFailures,0);
    assert.deepEqual(q.alternative.modelStats.placementFallbacks,[]);
    if(plan==='base')continue;
    const selected=Object.entries(q.points.nine).filter(([,e])=>e.plan);
    assert.equal(selected.length,1);
    const [[k,e]]=selected;
    assert.deepEqual(e.state,events[k].state);
    if(model)assert.deepEqual([k,e.plan],choices.find(([,p])=>p));
    else assert.deepEqual([k,e.plan],[j.only,plan]);
    const stop=e.state.round-1;
    for(const field of ['rounds','court'])assert.deepEqual(q.alternative[field].slice(0,stop),base.alternative[field].slice(0,stop));
    for(let r=1;r<=stop;r++){
      assert.deepEqual(q.actions[r],base.actions[r]);
      assert.deepEqual(q.alternative.gains[r],base.alternative.gains[r]);
    }
  }
}
export async function run(dir,jobs,model=null){
  const options=options9(model),file=s=>dir+'/'+s;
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
