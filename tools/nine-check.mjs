import assert from 'node:assert/strict';
import {runBatch} from '../lib/alpha-batch.mjs';
import {get,put,options9} from '../lib/nine-archive.mjs';

const transfer=process.argv[2]==='transfer',mode=transfer?'keep':'model';
const file=k=>(transfer?'transfer/':process.argv[2]==='confirm'?'confirm/':'')+k;
const tests=Object.values(get(file('report-data')).groups).flat().filter(r=>r.split==='test');
const jobs=tests.filter(r=>r.plan).map(r=>({seed:r.seed,only:transfer?'late':undefined,plans:[mode]}));
const verified=[];
if(jobs.length)await runBatch(new URL('silver-conditional.mjs',import.meta.url),jobs,8,p=>{
  const ref=get(file('holdout/'+p.seed)).results[mode];
  assert.deepEqual(p.results[mode],ref,'无缓存复跑不一致 '+p.seed);
  verified.push(p.seed);
},options9(transfer?null:get(file('policy')),false));
const sorted=a=>a.toSorted((a,b)=>a-b);
assert.deepEqual(sorted(verified),sorted(jobs.map(j=>j.seed)));
put(file('uncached'),{verified:sorted(verified),identical:true,selected:jobs.length,changed:tests.filter(r=>r.trajectory).length});
console.log('identical',verified.length,'selected',jobs.length);