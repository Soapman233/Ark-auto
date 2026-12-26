import {get as readSix,allHistory} from './silver-six-archive.mjs';
import {read,save,exists,frozen,tempo} from './silver-archive.mjs';
import {sampleBatch} from './seven-pool.mjs';
import assert from 'node:assert/strict';

const prefix='../court-07/';
export const get=k=>read(prefix+k),put=(k,v)=>save(prefix+k,v),has=k=>exists(prefix+k),freeze=(k,v)=>frozen(prefix+k,v);
export const parent=readSix('guarded');
export function archive(){
  const m=allHistory();
  for(const s of readSix('holdout/config').seeds){
    assert.ok(!m.has(s));
    m.set(s,{...readSix('holdout/'+s),group:'sixth'});
  }
  return m;
}
export async function runJobs(dir,jobs,model=null){
  const file=s=>dir+'/'+s;
  const options={tempo,court:true,includeOffers:true,retain:true,fifth:parent,seven:{model},branchCache:true};
  assert.equal(new Set(jobs.map(j=>j.seed)).size,jobs.length);
  freeze(file('config'),{jobs,options});
  const pending=jobs.filter(j=>!has(file(j.seed)));
  if(!pending.length)return;
  const clock=performance.now();
  const stats=await sampleBatch(new URL('../tools/silver-conditional.mjs',import.meta.url),pending,12,(pair,i)=>{
    const j=pending[i],b=pair.results.base;
    assert.equal(pair.seed,j.seed);
    for(const [plan,q] of Object.entries(pair.results)){
      assert.equal(q.seed,j.seed);
      assert.equal(q.alternative.seed,j.seed);
      if(j.kind)assert.equal(q.points.route?.kind,j.kind,'决策点不匹配 '+j.seed);
      if(plan==='base')continue;
      const route=q.points.route;
      assert.equal(route?.kind,b.points.route?.kind);
      assert.deepEqual(route?.state,b.points.route?.state);
      const n=q.points.earlyExit?q.points.earlyExit-1:route?.plan?route.state.round-1:b.alternative.rounds.length;
      for(const key of ['rounds','court'])assert.deepEqual(q.alternative[key].slice(0,n),b.alternative[key].slice(0,n));
      for(let r=1;r<=n;r++){
        assert.deepEqual(q.actions[r],b.actions[r]);
        assert.deepEqual(q.alternative.gains[r],b.alternative.gains[r]);
      }
    }
    put(file(pair.seed),pair);
  },options,{services:2,fast:true});
  const seconds=(performance.now()-clock)/1000;
  put(file('timing-'+pending.length),{stats,seconds,seeds:pending.map(j=>j.seed)});
  console.log(dir,pending.length,'jobs in',seconds.toFixed(2),'s');
}
