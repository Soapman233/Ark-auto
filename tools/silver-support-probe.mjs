import assert from 'node:assert/strict';
import {runBatch} from '../lib/alpha-batch.mjs';
import {tempo,read,save} from '../lib/silver-archive.mjs';
import {outcome} from '../lib/silver-results.mjs';
const probes=[['隐德来希'],['佩佩'],['隐德来希','佩佩'],['凛御银灰','佩佩']].flatMap((keep,i)=>
  [false,true].map(aim=>({id:i*2+Number(aim),base:true,keep,aim,center:keep.includes('佩佩')})));
const verify=process.argv[2]==='verify';
const seeds=[82794,82790];
const summary=[];
await runBatch(new URL('silver-conditional.mjs',import.meta.url),seeds.flatMap(s=>probes.map(()=>s)),probes.length,p=>{
  const original=read('holdout/'+p.seed);
  assert.deepEqual(p.decision,original.decision);
  assert.deepEqual(p.alternative.rounds.slice(0,13),original.alternative.rounds.slice(0,13));
  for(let i=1;i<=13;i++){
    assert.deepEqual(p.actions[i],original.actions[i]);
    assert.deepEqual(p.alternative.gains[i],original.alternative.gains[i]);
  }
  const id=p.seed+'-'+p.bossPlan.id;
  if(verify)assert.deepEqual(JSON.parse(JSON.stringify(p)),read('support/'+id));
  else save('support/'+id,p);
  const o=outcome(p.alternative);
  summary.push({id,win:o.wins,hidden:o.hidden,skill:o.skill,rear:o.rear,hp:p.alternative.rounds.at(-1).hp});
},{tempo,retain:true,court:true,includeOffers:true,probes});
assert.equal(new Set(summary.map(p=>p.id)).size,seeds.length*probes.length);
summary.sort((a,b)=>a.id.localeCompare(b.id));
if(!verify)save('support/summary',summary);
console.table(summary);
