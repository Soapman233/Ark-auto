// One reference pass for CPU single-state placement, then exact replay comparisons.
import assert from 'node:assert/strict';
import {isDeepStrictEqual} from 'node:util';
import {runBatch} from '../lib/alpha-batch.mjs';
import {tempo} from '../lib/silver-archive.mjs';
import {get,put} from '../lib/silver-six-archive.mjs';
const seeds=Array.from({length:24},(_,i)=>83101+i);
const [kind='reference',n='8',p='1']=process.argv.slice(2);
const workers=Number(n),services=Number(p);
const entry=new URL('silver-conditional.mjs',import.meta.url);
const options={court:true,includeOffers:true,retain:true,tempo,control:true};
const base=kind==='reference';
assert.ok(['reference','dynamic','fast'].includes(kind));
assert.equal(process.env.ARK_PLACEMENT_DEVICE??'cpu','cpu');
assert.equal(process.env.ARK_PLACEMENT_BATCH??'1','1');
const ref=seeds.map(s=>get('holdout/'+s).baseline),games=[],times=[];
const batch=base?runBatch:(await import('../lib/seven-pool.mjs')).sampleBatch;
const start=performance.now();
const stats=await batch(entry,seeds,workers,q=>{games.push(q);times.push((performance.now()-start)/1000);},
  options,{services,fast:kind==='fast'});
const seconds=(performance.now()-start)/1000;
assert.equal(games.length,seeds.length);
const mismatches=[],results=ref.map((g,i)=>{
  const q=games.find(q=>q.seed===g.seed);
  const other=q.alternative,fail=Object.keys(g).filter(k=>!isDeepStrictEqual(g[k],other[k]));
  if(fail.length)mismatches.push([g.seed,fail]);
  return {seed:g.seed,total:other.total,requests:other.modelStats.placementRequests};
});
const info={kind,workers,services,seeds,seconds,gamesPerMinute:60*seeds.length/seconds,
  mismatches,results,times,stats};
put('../court-07/speed/'+kind+'-'+workers+'-'+services,info);
console.log(kind,workers,services,seconds,info.gamesPerMinute,'mismatch',mismatches.length,mismatches[0],stats);
assert.equal(mismatches.length,0);
