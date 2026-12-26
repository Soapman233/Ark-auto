// Replay every newly selected route on the unmodified single-server path.
// Separately probe survival alternatives on already-seen full courts.
import assert from 'node:assert/strict';
import {get,put,runJobs,parent,has} from '../lib/seven-archive.mjs';
import {runBatch} from '../lib/alpha-batch.mjs';
import {tempo} from '../lib/silver-archive.mjs';
import {outcome7} from '../lib/seven-route.mjs';
const {consecutive,eligible}=get('report-data').groups;
const extra=has('stress-data')?Object.values(get('stress-data').groups).flat():[];
const publicProbes=new Set(extra.map(r=>r.seed));
const rows=[...consecutive,...eligible,...extra];
const selected=rows.filter(r=>r.plan||r.kind==='court');
const jobs=selected.map(r=>({seed:r.seed,plans:['model']}));
const verified=[];
await runBatch(new URL('silver-conditional.mjs',import.meta.url),jobs,8,p=>{
  const ref=get((publicProbes.has(p.seed)?'stress/':'holdout/')+p.seed).results.model;
  const q=p.results.model;
  assert.equal(q.alternative.seed,p.seed);
  for(const k of ['actions','points','alternative'])assert.deepEqual(q[k],ref[k],p.seed+' '+k);
  verified.push(p.seed);
},{tempo,court:true,includeOffers:true,retain:true,fifth:parent,seven:{model:get('policy')}});
assert.deepEqual(verified.sort((a,b)=>a-b),selected.map(r=>r.seed).sort((a,b)=>a-b));
put('uncached',{seeds:verified,identical:true});
console.log('uncached identical',verified.length);
const probes=rows.filter(r=>!publicProbes.has(r.seed)&&r.kind==='court').map(({seed})=>({seed,kind:'court',diagnose:true,
  plans:['base','anchor','guard','relay','exit','cover']}));
if(probes.length){
  await runJobs('diagnosis',probes);
  const audit=probes.map(({seed})=>{
    const {results}=get('diagnosis/'+seed);
    assert.deepEqual(results.base.alternative.rounds,get('holdout/'+seed).results.base.alternative.rounds);
    const summary={seed};
    for(const [name,q] of Object.entries(results)){
      const o=outcome7(q.alternative);
      summary[name]={win:o.win,hidden:o.hidden,skill:o.skill,streak:o.streak,rear:o.rear,
        life13:q.alternative.rounds[12]?.hp,peak:o.peak};
      console.log(seed,name,+o.win,+o.hidden,o.skill,o.streak,o.rear,summary[name].life13);
    }
    return summary;
  });
  put('diagnosis/summary',{postTest:true,audit});
}
