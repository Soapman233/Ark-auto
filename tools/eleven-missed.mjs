// Post-training diagnosis. These branches are never used to change the
// frozen weights, selection thresholds or the recorded benchmark outcomes.
import assert from 'node:assert/strict';
import {benchmark,get,put} from '../lib/eleven-store.mjs';
import {run11,verify11} from '../lib/eleven-sample.mjs';
import {choose,allow} from '../lib/eleven-control.mjs';
import {rankScore} from '../lib/bond-ranker.mjs';
import {outcome11} from '../lib/eleven-metrics.mjs';
const m=get('cycles/'+get('policy').rounds+'/candidate');
const jobs=[],coverage={};
const trunk=seed=>{
  const q=get('duel/'+seed).results;
  return q.base??q.model;
};
for(const seed of benchmark){
  const events=trunk(seed).points.eleven;
  const plans=['base'];
  for(const [p,e] of Object.entries(events)){
    const t=e.state.target;
    const row=coverage[t]??={arm:p,opportunities:0,above:0,selected:0};
    row.opportunities++;
    row.above+=+allow(m,p,e.state);
    row.selected+=+(choose(m,events)===p);
    if(p==='pallas'||p==='sargon')plans.push(p);
  }
  if(plans.length>1)jobs.push({seed,plans});
}
await run11('diagnosis',jobs);
const rows=[];
for(const j of jobs){
  const pair=get('diagnosis/'+j.seed);
  verify11(j,pair,null);
  const {base,...other}=pair.results;
  assert.deepEqual(base,trunk(j.seed));
  for(const [arm,r] of Object.entries(other)){
    const events=base.points.eleven,{state}=events[arm];
    rows.push({seed:j.seed,arm,target:state.target,detail:state.detail,round:state.round,
      score:rankScore(m.nets[arm],state.x),cutoff:m.thresholds[arm],selected:choose(m,events),
      base:outcome11(base.alternative),forced:outcome11(r.alternative)});
  }
}
put('diagnosis/summary',{postHoc:true,coverage,rows});
console.log('post-hoc openings',jobs.length,'actions',rows.length);