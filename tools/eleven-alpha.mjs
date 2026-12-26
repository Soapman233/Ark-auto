// Independent reference. The two observation hooks never change a model decision.
import {isMainThread} from 'node:worker_threads';
import assert from 'node:assert/strict';
import {playBatch} from '../lib/alpha-batch.mjs';
import {sampleBatch} from '../lib/seven-pool.mjs';
import {get,put,has,freeze,benchmark,protocol} from '../lib/eleven-store.mjs';
import {version} from '../lib/study.mjs';
if(isMainThread){
  freeze('protocol',protocol);
  const file=s=>'alpha/'+s;
  freeze(file('config'),{version,seeds:benchmark,models:protocol.alpha,fast:false,cache:false});
  const pending=benchmark.filter(s=>!has(file(s)));
  const t=performance.now();
  console.log('AlphaArk reference',pending.length,'pending');
  if(pending.length){
    const stats=await sampleBatch(import.meta.url,pending,12,(g,i)=>{
      assert.equal(g.seed,pending[i]);
      assert.equal(g.court.length,g.rounds.length);
      put(file(g.seed),g);
    },{court:true,includeOffers:true},{services:2,fast:false});
    put(file('timing-'+pending.length),{games:pending.length,seconds:(performance.now()-t)/1000,stats});
  }
  for(const s of benchmark)assert.equal(get(file(s)).seed,s);
  console.log('reference complete',benchmark.length);
}else{
  const {originalGame}=await import('../lib/webtrain-reference.mjs');
  await playBatch((seed,play)=>originalGame(play));
}