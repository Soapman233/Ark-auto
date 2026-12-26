// Post-test comparisons only. Never import these results into model selection.
import assert from 'node:assert/strict';
import {runBatch} from '../lib/alpha-batch.mjs';
import {tempo} from '../lib/silver-archive.mjs';
import {get,put,has,freeze} from '../lib/silver-six-archive.mjs';
import {outcome} from '../lib/silver-results.mjs';

for(const k of ['consecutive','eligible'])assert.ok(has(k));
assert.equal(process.env.ARK_PLACEMENT_DEVICE??'cpu','cpu');
assert.equal(process.env.ARK_PLACEMENT_BATCH??'1','1');
const saved=get('live/config'),model=get('guarded');
assert.deepEqual(model,saved.model);
const rows=saved.seeds.map(s=>get('live/'+s));
const selected=rows.filter(q=>q.points.level&&!q.points.delay);
const file=s=>'diagnosis/delay-'+s;
const seeds=selected.map(q=>q.seed);
freeze(file('config'),{seeds,tempo,mode:'post-test'});
const pending=seeds.filter(s=>!has(file(s)));
if(pending.length)await runBatch(new URL('silver-conditional.mjs',import.meta.url),pending,8,q=>{
  assert.ok(q.points.delay);
  put(file(q.seed),q);
},{tempo,court:true,includeOffers:true,retain:true,fifth:'delay'});
const changes=selected.map(p=>{
  const q=get(file(p.seed));
  assert.deepEqual(q.decision,p.decision);
  assert.deepEqual(q.points.level,p.points.level);
  const n=p.points.level.round-1;
  for(const key of ['court','rounds'])
    assert.deepEqual(q.alternative[key].slice(0,n),p.alternative[key].slice(0,n));
  for(let i=1;i<=n;i++){
    assert.deepEqual(q.actions[i],p.actions[i]);
    assert.deepEqual(q.alternative.gains[i],p.alternative.gains[i]);
  }
  const live=outcome(p.alternative),delayed=outcome(q.alternative);
  console.log(p.seed,'hidden',live.hidden,delayed.hidden,'peak',live.p.peak,delayed.p.peak);
  return {seed:p.seed,level:p.points.level,live,delayed};
});
put('diagnosis/summary',{postTest:true,changes});
