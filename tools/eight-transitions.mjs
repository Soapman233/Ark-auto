// Historical transfer check only. The original court experiment isolated
// court decisions. Replay possible R11 side decisions with all stages active.
import assert from 'node:assert/strict';
import {get,put,runEight,verifyPair} from '../lib/eight-archive.mjs';
import {outcome8} from '../lib/eight-choice.mjs';
import {summarize} from '../lib/seven-route.mjs';
const model=get('policy'),{rows,summary}=get('combined/audit');
assert.deepEqual(model.policy,summary.policy);
const index=new Map(rows.map(r=>[r.seed,r]));
const jobs=[];
for(const j of get('court/config').jobs){
  const row=index.get(j.seed),p=get('court/'+j.seed).results[row.first??'base'];
  const active=j.forceBuild?p.review?.eligible:!p.points.delay&&p.points.resume?.take;
  if(!active)jobs.push({seed:j.seed,forceBuild:j.forceBuild,plans:['base','model']});
}
await runEight('transitions',jobs,model);
const cases=[];
for(const job of jobs){
  const pair=get('transitions/'+job.seed);
  verifyPair(job,pair);
  const row=index.get(job.seed),q=pair.results.model??pair.results.base;
  assert.deepEqual(row.base,outcome8(pair.results.base.alternative));
  const choice=q.points.eight.side;
  const live=outcome8(q.alternative);
  if(choice?.plan)cases.push({seed:job.seed,first:row.first,side:choice.plan,
    target:choice.state.target,isolated:row.chosen,live});
  else assert.deepEqual(live,row.chosen);
  row.chosen=live;
}
const lost=rows.filter(r=>r.base.hidden&&!r.chosen.hidden||r.base.win&&!r.chosen.win);
const report={checked:jobs.map(j=>j.seed),cases,base:summary.base,chosen:summarize(rows,'chosen'),
  lost:lost.map(r=>r.seed)};
put('combined/transitions',report);
console.log('transitions',report.checked.length,'side',cases.map(c=>c.seed),'lost',report.lost);