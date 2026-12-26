// Frozen R13 retention-only rule, tested after the timing ablation.
// Keep this cohort separate from both former comparisons.
import assert from 'node:assert/strict';
import {get,put,freeze,history9,run,verify} from '../lib/nine-archive.mjs';
import {openingAvailability,restrictedOpenings} from '../lib/silver-openings.mjs';
import {score,highOutside} from '../lib/nine-metrics.mjs';
import {outcome8} from '../lib/eight-choice.mjs';
import {isDeepStrictEqual} from 'node:util';

const consecutive=Array.from({length:128},(_,i)=>102101+i);
const {noCore,doubleDraw}=await restrictedOpenings(103101,64);
const restricted=[...noCore,...doubleDraw];
const seeds=[...consecutive,...restricted],past=history9();
for(const prefix of ['','confirm/'])for(const j of get(prefix+'holdout/config').jobs)past.set(j.seed,null);
assert.equal(new Set(seeds).size,256);
assert.ok(seeds.every(s=>!past.has(s)));
freeze('transfer/groups',{consecutive,restricted,noCore,doubleDraw});
freeze('transfer/rule',{type:'keep',from:13,minLayers:260,maxLayers:470,minHP:8,
  targets:['莱塔尼亚','奥术','聚合','萨尔贡','助力']});
const jobs=seeds.map(seed=>({seed,only:'late',plans:['base','keep']}));
await run('transfer/holdout',jobs);
const pools=new Map((await openingAvailability(seeds)).map(p=>[p.seed,p]));
const data=new Map();
for(const j of jobs){
  const pair=get('transfer/holdout/'+j.seed),{base,keep}=pair.results;
  verify(j,pair,null);
  const {bans,unavailable,missing,eligible}=pools.get(j.seed);
  assert.deepEqual(bans,base.alternative.bans);
  if(restricted.includes(j.seed))assert.ok(!eligible);
  if(noCore.includes(j.seed))assert.ok(unavailable.includes('莱塔尼亚'));
  if(doubleDraw.includes(j.seed))assert.ok(!unavailable.includes('莱塔尼亚')&&bans.includes('精准')&&bans.includes('奥术'));
  const report=keep??base;
  const acted=Object.values(report.actions).some(a=>a.ninePick);
  data.set(j.seed,{seed:j.seed,split:'test',target:base.points.nine.late?.state?.target??null,
    plan:keep?'keep':null,acted,bans,unavailable,missing,base:outcome8(base.alternative),
    chosen:outcome8(report.alternative),trajectory:!isDeepStrictEqual(base.alternative.rounds,report.alternative.rounds)});
}
const summary={},groups={};
for(const [k,ids] of Object.entries({consecutive,restricted,noCore,doubleDraw,all:seeds})){
  const rows=ids.map(s=>data.get(s));
  if(['consecutive','restricted'].includes(k))groups[k]=rows;
  const a=score(rows,'base'),b=score(rows,'chosen');
  summary[k]={base:a,chosen:b,selected:rows.filter(r=>r.plan).length,acted:rows.filter(r=>r.acted).map(r=>r.seed),
    added:rows.filter(r=>highOutside(r.chosen)&&!highOutside(r.base)).map(r=>r.seed),
    lost:rows.filter(r=>!highOutside(r.chosen)&&highOutside(r.base)).map(r=>r.seed)};
  console.log(k,[a.hidden,b.hidden,a.doubleHigh,b.doubleHigh,a.otherHigh,b.otherHigh],summary[k].selected,summary[k].acted);
}
put('transfer/summary',summary);
put('transfer/report-data',{groups});
