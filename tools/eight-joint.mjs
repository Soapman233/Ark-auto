// A later safety choice can be different after taking an earlier upgrade.
// Replay those paths in the live engine. All single choices have already
// been played with the same fixed seventh-round continuation.
import assert from 'node:assert/strict';
import {get,put,runEight,verifyPair} from '../lib/eight-archive.mjs';
import {choose8,outcome8} from '../lib/eight-choice.mjs';
import {summarize} from '../lib/seven-route.mjs';

const model=get('candidate');
function route(q){
  return Object.entries(q.points.eight).map(([k,e])=>({...choose8(model,k,e.state),round:e.state.round}))
    .filter(e=>e.plan).sort((a,b)=>a.round-b.round).map(e=>e.plan);
}
const jobs=get('court/config').jobs,overlap=[],rows=[];
for(const j of jobs){
  const {results}=get('court/'+j.seed),[first]=route(results.base);
  const chosen=first?results[first]:results.base;
  const selected=route(chosen);
  assert.equal(selected[0],first);
  if(selected.length>1)overlap.push({...j,plans:['base','model']});
  rows.push({seed:j.seed,first,base:outcome8(results.base.alternative),chosen:outcome8(chosen.alternative)});
}
const dir='combined/safety-first-'+Object.values(model.policy).map(p=>
  [p.allowed.join('-'),p.limit,p.rule].join('_')).join('__');
if(overlap.length){
  await runEight(dir,overlap,model);
  for(const j of overlap){
    const pair=get(dir+'/'+j.seed);
    verifyPair(j,pair);
    const row=rows.find(r=>r.seed===j.seed);
    assert.deepEqual(row.base,outcome8(pair.results.base.alternative));
    row.chosen=outcome8(pair.results.model.alternative);
    row.interventions=route(pair.results.model);
  }
}
const losses=rows.filter(r=>r.base.win&&!r.chosen.win||r.base.hidden&&!r.chosen.hidden||
  r.base.hidden&&r.base.peak===999&&r.chosen.peak!==999);
const summary={policy:model.policy,joint:overlap.map(j=>j.seed),losses:losses.map(r=>r.seed),
  base:summarize(rows,'base'),chosen:summarize(rows,'chosen')};
put('combined/audit',{summary,rows});
console.log('combined replay',summary.joint,'lost',summary.losses);
for(const o of [summary.base,summary.chosen])console.log(o.wins,o.hidden,o.doubleHigh,o.courtHigh,o.courtCap,o.effective,o.rear);
assert.equal(losses.length,0);
assert.ok(summary.chosen.doubleHigh>=summary.base.doubleHigh&&summary.chosen.courtHigh>=summary.base.courtHigh);
