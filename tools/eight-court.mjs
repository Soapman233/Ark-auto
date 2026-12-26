// Revisit previously played courtyards, including partial formations. Later
// test seeds never enter these groups. Preserve the ordinary R13/14 choice.
import {get,freeze,history8,runEight,verifyPair} from '../lib/eight-archive.mjs';
import {get as seven} from '../lib/seven-archive.mjs';
import assert from 'node:assert/strict';

const jobs=[],data=history8();
const prior=new Set(seven('branches/config').jobs.filter(j=>j.kind==='court').map(j=>j.seed));
for(const p of data.values()){
  const last=p.group==='seventh';
  if(last?!p.points.start?.take:!p.review?.eligible)continue;
  jobs.push({seed:p.seed,forceBuild:!last,courtOnly:true,plans:['base','merge','invest','guard','exit']});
}
jobs.sort((a,b)=>Number(prior.has(b.seed))-Number(prior.has(a.seed))||b.seed-a.seed);
await runEight('court',jobs);
const eligible={elite:[],escape:[]};
for(const j of jobs){
  const p=data.get(j.seed),pair=get('court/'+j.seed);
  verifyPair(j,pair);
  const q=pair.results.base;
  if(p.group==='seventh')assert.deepEqual(q.alternative.rounds,p.baseline.rounds);
  else assert.deepEqual(q.alternative.rounds.slice(0,10),p.alternative.rounds.slice(0,10));
  for(const k of Object.keys(eligible))if(q.points.eight[k])eligible[k].push(j.seed);
}
freeze('court/seeds',eligible);
console.log('Pepe',eligible.elite.length,'sustain',eligible.escape.length);
