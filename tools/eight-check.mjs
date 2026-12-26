// Compare the exact played actions and results with the original single
// placement server, without the fast linear kernel or shared branch cache.
import assert from 'node:assert/strict';
import {runBatch} from '../lib/alpha-batch.mjs';
import {get,put,options8} from '../lib/eight-archive.mjs';
const extra=process.argv[2]==='extra',policy=get('policy');
const groups=get(extra?'extra-data':'report-data').groups;
const tests=extra?groups.extra:['consecutive','eligible','restricted'].flatMap(k=>groups[k]);
const verified=[],jobs=tests.filter(r=>r.plan||r.options.some(e=>e.kind==='escape')).map(r=>({
  seed:r.seed,plans:[r.plan?'model':'base']}));
const entry=new URL('silver-conditional.mjs',import.meta.url);
if(jobs.length)await runBatch(entry,jobs,8,p=>{
  const raw=get((extra?'extra/':'holdout/')+p.seed);
  for(const [name,q] of Object.entries(p.results)){
    assert.equal(q.alternative.seed,p.seed);
    assert.deepEqual(q,raw.results[name],p.seed+' '+name);
  }
  verified.push(p.seed);
},options8(policy,false));
const sorted=a=>a.slice().sort((x,y)=>x-y);
assert.deepEqual(sorted(verified),sorted(jobs.map(j=>j.seed)));
const report={verified:sorted(verified),identical:true,selected:tests.filter(r=>r.plan).length,
  changed:tests.filter(r=>r.changed).length};
put(extra?'extra-uncached':'uncached',report);
console.log('uncached',verified.length,'selected',report.selected,'changed',report.changed);
