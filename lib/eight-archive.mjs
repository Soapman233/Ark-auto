import assert from 'node:assert/strict';
import {read,save,exists,frozen,tempo} from './silver-archive.mjs';
import {archive,parent,get as seven} from './seven-archive.mjs';
import {sampleBatch} from './seven-pool.mjs';
import {kindOf} from './eight-choice.mjs';
import {version} from './study.mjs';

const root='../court-08/';
export const get=k=>read(root+k), put=(k,v)=>save(root+k,v), has=k=>exists(root+k),freeze=(k,v)=>frozen(root+k,v);
export const seventh=seven('policy');
export function history8(){
  const data=archive();
  for(const dir of ['holdout','stress']){
    for(const j of seven(dir+'/config').jobs){
      const {base,model}=seven(dir+'/'+j.seed).results;
      const ref=model??base;
      assert.ok(!data.has(j.seed));
      data.set(j.seed,{...ref,baseline:ref.alternative,group:'seventh'});
    }
  }
  assert.equal(data.size,2000);
  return data;
}
export const options8=(model,branchCache=true)=>({tempo,court:true,includeOffers:true,retain:true,
  fifth:parent,seven:{model:seventh},eight:{model},branchCache});
export function verifyPair(j,pair){
  assert.equal(pair.seed,j.seed);
  const {base}=pair.results;
  assert.ok(base);
  for(const [plan,q] of Object.entries(pair.results)){
    assert.equal(q.seed,j.seed);
    assert.equal(q.alternative.seed,j.seed);
    assert.equal(q.alternative.modelStats.actionFailures,0);
    assert.deepEqual(q.alternative.modelStats.placementFallbacks,[]);
    if(plan==='base')continue;
    const changed=Object.entries(q.points.eight).filter(([,e])=>e.plan)
      .sort((a,b)=>a[1].state.round-b[1].state.round);
    assert.ok(changed.length>0);
    const [kind,event]=changed[0];
    if(plan!=='model'){
      assert.equal(kind,kindOf(plan));assert.equal(event.plan,plan);
      assert.equal(changed.length,1);
    }
    assert.deepEqual(event.state,base.points.eight[kind].state);
    const n=event.state.round-1;
    for(const key of ['rounds','court'])assert.deepEqual(q.alternative[key].slice(0,n),base.alternative[key].slice(0,n));
    for(let i=1;i<=n;i++){
      assert.deepEqual(q.alternative.gains[i],base.alternative.gains[i]);
      assert.deepEqual(q.actions[i],base.actions[i]);
    }
  }
}
export async function runEight(dir,jobs,model=null){
  assert.equal(new Set(jobs.map(j=>j.seed)).size,jobs.length);
  const options=options8(model),file=s=>dir+'/'+s;
  freeze(file('config'),{version,jobs,options});
  const pending=jobs.filter(j=>!has(file(j.seed)));
  console.log(dir,'jobs',jobs.length,'pending',pending.length);
  if(!pending.length)return;
  const start=performance.now();
  let games=0;
  const stats=await sampleBatch(new URL('../tools/silver-conditional.mjs',import.meta.url),pending,12,(pair,i)=>{
    const j=pending[i];
    verifyPair(j,pair);
    games+=Object.keys(pair.results).length;
    put(file(j.seed),pair);
  },options,{services:2,fast:true});
  const seconds=(performance.now()-start)/1000;
  put(file('timing-'+pending.length),{seconds,games,seeds:pending.map(j=>j.seed),stats});
  console.log(dir,games,'games in',seconds.toFixed(2),'s');
}
