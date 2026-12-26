// Paired post-test analysis on the same openings, not a new test set.
// Include all qualifying R12 boards, even if they later lose or already win.
import assert from 'node:assert/strict';
import {get,put,run,verify} from '../lib/nine-archive.mjs';
import {lateCandidate} from '../lib/nine-control.mjs';
import {score,highOutside} from '../lib/nine-metrics.mjs';
import {outcome8} from '../lib/eight-choice.mjs';

const keep=process.argv[2]==='keep',dir=keep?'keep':'late',plan=keep?'keep':'engine';
const jobs=[];
for(const prefix of ['','confirm/']){
  for(const {seed} of get(prefix+'holdout/config').jobs){
    if(lateCandidate(get(prefix+'holdout/'+seed).results.base.alternative.rounds[11]))
      jobs.push({seed,prefix,only:'late',plans:['base',plan]});
  }
}
await run(dir,jobs);
const rows=[];
for(const j of jobs){
  const pair=get(dir+'/'+j.seed);
  verify(j,pair,null);
  const {base,[plan]:engine}=pair.results;
  assert.deepEqual(base.alternative,get(j.prefix+'holdout/'+j.seed).results.base.alternative);
  const state=base.points.nine.late?.state;
  if(state)assert.deepEqual(state,lateCandidate(base.alternative.rounds[11]));
  rows.push({seed:j.seed,target:state?.target??null,base:outcome8(base.alternative),
    chosen:outcome8(engine?.alternative??base.alternative)});
}
const added=rows.filter(r=>highOutside(r.chosen)&&!highOutside(r.base)).map(r=>r.seed);
const lost=rows.filter(r=>!highOutside(r.chosen)&&highOutside(r.base)).map(r=>r.seed);
const summary={base:score(rows,'base'),chosen:score(rows,'chosen'),selected:rows.filter(r=>r.target).length,added,lost};
put(dir+'/summary',{summary,rows});
console.log(summary);