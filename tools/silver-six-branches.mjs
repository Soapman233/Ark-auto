import assert from 'node:assert/strict';
import {runBatch} from '../lib/alpha-batch.mjs';
import {tempo,redirect,read} from '../lib/silver-archive.mjs';
import {get,has,put,freeze,allHistory,reached,supportPlan} from '../lib/silver-six-archive.mjs';
import {supportFeatures} from '../lib/silver-endgame.mjs';

const games=allHistory();
for(const mode of ['support','delay']){
  const support=mode==='support';
  const seeds=[...games.values()].filter(p=>support?reached(p):p.group==='fifth'&&redirect(p)).map(p=>p.seed);
  const file=s=>mode+'/'+s;
  const options={tempo,retain:true,court:true,includeOffers:true,...(support?
    {fifth:'trace',reviewMode:'probe',bossPlan:supportPlan}:{fifth:'delay'})};
  freeze(file('config'),{seeds,options,supportFeatures});
  function check(q){
    const p=games.get(q.seed),r=support?14:redirect(p);
    assert.deepEqual(q.decision,p.decision);
    if(support){
      assert.deepEqual(q.review,p.review);
      assert.equal(q.points.endgame.x.length,supportFeatures.length);
      if([82790,82794].includes(q.seed))
        assert.deepEqual(q.alternative.rounds,read('support/'+q.seed+'-1').alternative.rounds);
    }else assert.ok(q.points.delay&&q.points.level.round===r);
    for(const key of ['rounds','court'])
      assert.deepEqual(q.alternative[key].slice(0,r-1),p.alternative[key].slice(0,r-1));
    for(let i=1;i<r;i++){
      assert.deepEqual(q.actions[i],p.actions[i]);
      assert.deepEqual(q.alternative.gains[i],p.alternative.gains[i]);
    }
  }
  const pending=seeds.filter(s=>!has(file(s)));
  if(pending.length)await runBatch(new URL('silver-conditional.mjs',import.meta.url),pending,6,q=>{
    check(q);
    put(file(q.seed),q);
  },options);
  for(const s of seeds)check(get(file(s)));
  console.log(mode,seeds.length,'matched');
}
