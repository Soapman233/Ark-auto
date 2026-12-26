// Exploratory paired analysis after evaluation. No parameter selection here.
import assert from 'node:assert/strict';
import {read,save,tempo,finishing,redirect} from '../lib/silver-archive.mjs';
import {outcome} from '../lib/silver-results.mjs';
import {runBatch} from '../lib/alpha-batch.mjs';
import {releaseCourt} from '../lib/silver-policy.mjs';

const data=read('holdout/config'),summary=[];
assert.deepEqual(data.seeds,[...read('consecutive').seeds,...read('eligible').seeds]);
const cases=data.seeds.map(s=>read('holdout/'+s)).filter(p=>p.decision);
for(const phase of ['finish','delay']){
  const selected=cases.filter(p=>{
    if(phase==='finish')return finishing(p);
    if(!redirect(p))return false;
    const q=read('live/'+p.seed);
    return q.points.start.take&&!q.points.delay;
  });
  const seeds=selected.map(p=>p.seed);
  if(!seeds.length)continue;
  await runBatch(new URL('silver-conditional.mjs',import.meta.url),seeds,6,q=>{
    const p=selected.find(p=>p.seed===q.seed);
    const late=phase==='finish',r=late?14:redirect(p);
    const ref=late?p.alternative:read('live/'+q.seed).alternative;
    assert.deepEqual(p.decision,q.decision);
    assert.ok(late?q.points.release:q.points.delay);
    assert.deepEqual(q.alternative.rounds.slice(0,r-1),ref.rounds.slice(0,r-1));
    for(let i=1;i<r;i++){
      assert.deepEqual(q.actions[i],p.actions[i]);
      assert.deepEqual(q.alternative.gains[i],p.alternative.gains[i]);
    }
    const id=phase+'-'+q.seed;
    save('diagnosis/'+id,q);
    const a=outcome(ref),b=outcome(q.alternative);
    summary.push({id,round:r,applies:late?releaseCourt(q.points.boss):false,
      from:a.hidden,to:b.hidden,peakWas:a.p.peak,peakNow:b.p.peak,
      skillWas:a.skill,skillNow:b.skill,rear:b.rear});
  },{court:true,includeOffers:true,retain:true,tempo,fifth:phase});
}
summary.sort((a,b)=>a.id.localeCompare(b.id));
save('diagnosis/summary',summary);
console.table(summary);
