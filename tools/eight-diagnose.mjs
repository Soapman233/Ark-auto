// Post-test probes only. Do not feed these seeds back into training or selection.
import assert from 'node:assert/strict';
import {get,put,runEight,verifyPair} from '../lib/eight-archive.mjs';
import {outcome8,plans8} from '../lib/eight-choice.mjs';
const extra=process.argv[2]==='extra',root=extra?'extra/':'holdout/',dir=extra?'extra-diagnosis':'diagnosis';
const {groups}=get(extra?'extra-data':'report-data');
const cases=(extra?groups.extra:['consecutive','eligible','restricted'].flatMap(k=>groups[k])).filter(r=>
  r.base.high.length!==r.chosen.high.length||r.base.effective||r.chosen.effective);
const jobs=cases.map(r=>({seed:r.seed,plans:['base',...Object.keys(get(root+r.seed).results.base.points.eight)
  .flatMap(k=>plans8[k])]}));
await runEight(dir,jobs);
const records=[];
for(const j of jobs){
  const pair=get(dir+'/'+j.seed);
  verifyPair(j,pair);
  const {base,model}=get(root+j.seed).results;
  assert.deepEqual(base,pair.results.base);
  const outcomes=Object.fromEntries(Object.entries({...pair.results,model:model??base})
    .map(([plan,p])=>[plan,outcome8(p.alternative)]));
  records.push({seed:j.seed,outcomes});
  console.log(j.seed,Object.entries(outcomes).map(([k,o])=>k+': '+[o.hidden,o.peak,o.skill,o.bonds.助力??0,o.bonds.萨尔贡??0,o.effective].join('/')).join('  '));
}
put(dir+'/summary',records);