import assert from 'node:assert/strict';
import {isDeepStrictEqual} from 'node:util';
import {get,put,has} from '../lib/seven-archive.mjs';
import {summarize} from '../lib/seven-route.mjs';
import {openingAvailability} from '../lib/silver-openings.mjs';

const report=get('report-data').groups,result={};
if(has('stress-data'))Object.assign(report,get('stress-data').groups);
const testGroups=['consecutive','eligible','noCore','doubleDraw'].filter(k=>report[k]);
const hit=o=>o.hidden&&o.high.length>0;
const tally=rows=>{
  const stats={games:rows.length};
  for(const k of ['base','chosen']){
    const {hidden,doubleHigh,multi,counts}=summarize(rows,k);
    stats[k]={hidden,doubleHigh,multi,counts};
  }
  stats.gains=rows.filter(r=>hit(r.chosen)&&!hit(r.base)).map(r=>r.seed);
  stats.losses=rows.filter(r=>!hit(r.chosen)&&hit(r.base)).map(r=>r.seed);
  return stats;
};
const openings=await openingAvailability(testGroups.flatMap(k=>report[k].map(r=>r.seed)));
const pool=new Map(openings.map(o=>[o.seed,o]));
for(const k of testGroups){
  const supplemental=k==='noCore'||k==='doubleDraw';
  const rows=report[k];
  const changed=[],cache={econ:0,econHits:0,placement:0,placementHits:0};
  const combos=new Map();
  for(const r of rows){
    const p=pool.get(r.seed);
    assert.deepEqual(p.bans,r.bans);
    if(k==='eligible')assert.ok(p.eligible);
    if(supplemental)assert.ok(!p.eligible);
    if(k==='noCore')assert.ok(p.unavailable.includes('莱塔尼亚'));
    if(k==='doubleDraw')assert.ok(!p.unavailable.includes('莱塔尼亚')&&r.bans.includes('精准')&&r.bans.includes('奥术'));
    const q=get((supplemental?'stress/':'holdout/')+r.seed);
    for(const name of Object.keys(cache))cache[name]+=q.cache[name];
    const {base,model}=q.results;
    if(model&&!isDeepStrictEqual(base.alternative.rounds,model.alternative.rounds))changed.push(r.seed);
    const combo=p.unavailable.toSorted().join('、');
    if(!combos.has(combo))combos.set(combo,[]);
    combos.get(combo).push(r);
  }
  const banned=Object.fromEntries([...new Set(rows.flatMap(r=>r.bans))].sort()
    .map(n=>[n,tally(rows.filter(r=>r.bans.includes(n)))]));
  const unavailable=Object.fromEntries([...new Set(rows.flatMap(r=>pool.get(r.seed).unavailable))].sort()
    .map(n=>[n,tally(rows.filter(r=>pool.get(r.seed).unavailable.includes(n)))]));
  const joint=Object.fromEntries([...combos].map(([name,v])=>[name,tally(v)]));
  const missing=tally(rows.filter(r=>!pool.get(r.seed).eligible));
  const noLeithania=tally(rows.filter(r=>pool.get(r.seed).unavailable.includes('莱塔尼亚')));
  const present=tally(rows.filter(r=>!pool.get(r.seed).unavailable.includes('莱塔尼亚')));
  const all=tally(rows);
  result[k]={all,cache,changed,missing,noLeithania,present,banned,unavailable,joint};
  console.log(k,'combinations',combos.size,'trajectory changes',changed.length,'gains',all.gains,'losses',all.losses);
  for(const [n,v] of Object.entries({missing,noLeithania,present})){
    console.log(n,v.games,v.chosen.hidden,v.base.doubleHigh,v.chosen.doubleHigh,v.chosen.counts);
  }
}
put('pools',openings);
put('coverage',result);
