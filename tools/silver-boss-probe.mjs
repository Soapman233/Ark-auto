// Post-test diagnosis. These counterfactuals never feed the locked test report.
import assert from 'node:assert/strict';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {runBatch} from '../lib/alpha-batch.mjs';
import {outcome} from '../lib/silver-results.mjs';

const root=new URL('../runs/bond-training/court-04/',import.meta.url);
const read=k=>JSON.parse(readFileSync(new URL(k+'.json',root),'utf8'));
const save=(k,data)=>writeFileSync(new URL('boss-probe/'+k+'.json',root),JSON.stringify(data));
const mode=process.argv[2]??'boss';
assert.ok(['boss','pairs','final','verify'].includes(mode));
const verify=mode==='verify',last=mode==='final'||verify,pairs=mode==='pairs'||last;
const plans=last?[[10,8,'RIGHT'],[10,8,'DOWN'],[9,8,'RIGHT'],[9,8,'DOWN'],[9,7,'DOWN'],
  [10,9,'RIGHT'],[9,9,'RIGHT'],[11,8,'UP']].map((final,i)=>({id:'final-'+i,base:true,pair:[9,7,'DOWN'],final})):
  pairs?[[9,7,'RIGHT'],[9,7,'UP'],[9,7,'DOWN'],[9,7,'LEFT'],[10,6,'RIGHT'],
  [10,7,'RIGHT'],[9,7,'RIGHT'],[9,7,'UP']].map((pair,i)=>({id:'pair-'+i,base:true,pair,helper:i>=6})):
  [{id:'base',base:true},
  ...[true,false].flatMap(stacks=>[[9,6],[10,7],null].map((focus,i)=>({
    id:(stacks?'support-':'damage-')+i,stacks,cloud:false,focus}))),
  {id:'cloud',cloud:true,stacks:true,focus:[9,6]}];
const probes=verify?plans.filter(p=>p.id==='final-6'):plans;
const seeds=pairs?[80512]:[80512,80616];
const previous=new Map(seeds.map(s=>[s,read('holdout/'+s)]));
const summary=[];
mkdirSync(new URL('boss-probe/',root),{recursive:true});
await runBatch(new URL('silver-conditional.mjs',import.meta.url),seeds.flatMap(s=>probes.map(()=>s)),probes.length,p=>{
  const ref=previous.get(p.seed),g=p.alternative;
  if(last)assert.deepEqual(g.rounds.slice(0,14),read('boss-probe/80512-pair-2').alternative.rounds.slice(0,14));
  assert.deepEqual(p.decision,ref.decision);
  for(const key of ['rounds','court'])assert.deepEqual(g[key].slice(0,13),ref.alternative[key].slice(0,13));
  for(let i=1;i<=13;i++){
    assert.deepEqual(g.gains[i],ref.alternative.gains[i]);
    assert.deepEqual(p.actions[i],ref.actions[i]);
  }
  if((p.seed===80512&&p.bossPlan.id==='cloud')||(p.seed===80616&&p.bossPlan.id==='base'))
    assert.deepEqual(g.rounds,ref.alternative.rounds);
  const o=outcome(g);
  const id=p.seed+'-'+p.bossPlan.id;
  summary.push({id,win:g.win,hidden:o.hidden,skill:o.skill,hp:g.rounds.at(-1).hp,
    effective:o.effectiveRounds,rear:o.rear,bossSkill:g.rounds[13].bonds.灵巧??0});
  if(verify)assert.deepEqual(JSON.parse(JSON.stringify(p)),read('boss-probe/'+id));
  else save(id,p);
},{tempo:read('holdout/config').tempo,retain:true,court:true,includeOffers:true,probes});
assert.equal(new Set(summary.map(p=>p.id)).size,seeds.length*probes.length);
summary.sort((a,b)=>a.id.localeCompare(b.id));
if(!verify)save(last?'final':pairs?'pairs':'summary',summary);
console.table(summary);
