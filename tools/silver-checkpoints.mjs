import assert from 'node:assert/strict';
import {runBatch} from '../lib/alpha-batch.mjs';
import {history,tempo,redirect,finishing,read,exists,save,frozen} from '../lib/silver-archive.mjs';
import {levelFeatures} from '../lib/silver-checkpoints.mjs';

const games=history();
assert.ok(!process.argv[2]||['finish','delay'].includes(process.argv[2]));
for(const phase of ['finish','delay']){
  if(process.argv[2]&&process.argv[2]!==phase)continue;
  const seeds=[...games.values()].filter(phase==='finish'?finishing:redirect).map(p=>p.seed);
  const id=s=>phase+'/'+s;
  frozen(id('config'),{rule:'court-05-interventions-v1',phase,seeds,tempo,levelFeatures});
  function check(q){
    const p=games.get(q.seed);
    const r=phase==='finish'?14:redirect(p);
    assert.ok(q.points[phase==='finish'?'release':'delay']);
    if(phase==='delay')assert.equal(q.points.level.round,r);
    else assert.ok(Number.isInteger(q.points.boss.shop));
    assert.deepEqual(q.decision,p.decision);
    for(const key of ['rounds','court'])assert.deepEqual(q.alternative[key].slice(0,r-1),p.alternative[key].slice(0,r-1));
    for(let i=1;i<r;i++){
      assert.deepEqual(q.actions[i],p.actions[i]);
      assert.deepEqual(q.alternative.gains[i],p.alternative.gains[i]);
    }
  }
  const pending=seeds.filter(s=>!exists(id(s))||(phase==='finish'&&!read(id(s)).points.boss.shop));
  if(pending.length)await runBatch(new URL('silver-conditional.mjs',import.meta.url),pending,6,q=>{
    check(q);
    if(exists(id(q.seed)))assert.deepEqual(read(id(q.seed)).alternative.rounds,q.alternative.rounds);
    save(id(q.seed),q);
  },{court:true,includeOffers:true,tempo,retain:true,fifth:phase});
  for(const s of seeds)check(read(id(s)));
  console.log(phase,seeds.length,'matched');
}
