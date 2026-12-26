// Sample the underrepresented targets separately. Only the R10 closing board,
 // bans and the earlier decision to avoid the court determine eligibility.
import assert from 'node:assert/strict';
import {history8,runEight,freeze,get,verifyPair} from '../lib/eight-archive.mjs';
import {parent} from '../lib/seven-archive.mjs';
import {openSix} from '../lib/silver-six.mjs';
import {sideFromRow} from '../lib/eight-side.mjs';
const history=history8(),pools=new Map();
for(const p of history.values()){
  if(p.group==='seventh'?p.points.start?.take:p.review?.eligible||openSix(parent,p.decision).take)continue;
  const s=sideFromRow(p.baseline.rounds[9],p.baseline.bans);
  if(!s)continue;
  const bucket=s.rare?s.target:'second';
  if(!pools.has(bucket))pools.set(bucket,[]);
  pools.get(bucket).push(p.seed);
}
const selected={};
for(const [name,seeds] of pools){
  selected[name]=seeds.toSorted((a,b)=>(Math.imul(a,2654435761)>>>0)-(Math.imul(b,2654435761)>>>0))
    .slice(0,name==='second'?60:32);
  console.log(name,selected[name].length,'of',seeds.length);
}
const jobs=Object.values(selected).flat().map(seed=>({seed,plans:['base','feed','pair']}));
await runEight('side',jobs);
for(const j of jobs){
  const p=history.get(j.seed),pair=get('side/'+j.seed);
  verifyPair(j,pair);
  const q=pair.results.base;
  assert.deepEqual(q.points.eight.side?.state,sideFromRow(p.baseline.rounds[9],p.baseline.bans),'R10 '+j.seed);
  const prior=p.group==='seventh'?15:12;
  assert.deepEqual(q.alternative.rounds.slice(0,prior),p.baseline.rounds.slice(0,prior),'R12 '+j.seed);
}
freeze('side/seeds',selected);
console.log('matched',jobs.length);
