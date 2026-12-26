import assert from 'node:assert/strict';
import {run,history9,get,freeze,verify} from '../lib/nine-archive.mjs';
import {midFromRow} from '../lib/nine-mid.mjs';
import {stages} from '../lib/nine-control.mjs';
import {getVersionData} from '../.runtime/engine/server/data.js';
import {version} from '../lib/study.mjs';
const past=history9(),gd=getVersionData(version);
const cold=['伊比利亚','炎','维多利亚','谢拉格','萨尔贡','叙拉古','乌萨斯'];
const members=new Map(Object.values(gd.chess).filter(c=>!c.isGolden).map(c=>[c.name,c.bonds.map(k=>gd.bonds[k].name)]));
const order=(a,b)=>(Math.imul(a,2654435761)>>>0)-(Math.imul(b,2654435761)>>>0);
const selected=new Set(),jobs=[],buckets={};
function add(only,name,seeds,limit){
  const ids=seeds.filter(s=>!selected.has(s)).sort(order).slice(0,limit);
  for(const seed of ids){selected.add(seed);jobs.push({seed,only,plans:['base',...stages[only]]});}
  buckets[only+'-'+name]=ids;
}
const mid={},op={};
for(const [seed,{baseline:g}] of past){
  const state=midFromRow(g.rounds[8],g.bans);
  if(state)(mid[state.target]??=[]).push(seed);
  const row=g.rounds[4];
  if(row?.hp>=10)for(const t of cold)if(!g.bans.includes(t)&&row.units.some(u=>members.get(u.replace(/^★/,'')).includes(t)))
    (op[t]??=[]).push(seed);
}
for(const t of ['萨尔贡','聚合','助力','奥术','莱塔尼亚'])add('mid',t,mid[t]??[],['奥术','莱塔尼亚'].includes(t)?50:32);
for(const t of cold)add('open',t,op[t]??[],32);
add('open','other',[...past.keys()],Math.max(0,210-jobs.filter(j=>j.only==='open').length));
console.log(Object.entries(buckets).map(([k,v])=>[k,v.length]));
freeze('buckets',buckets);
await run('sample',jobs);
const counts={};
for(const j of jobs){
  const pair=get('sample/'+j.seed),q=pair.results.base;
  verify(j,pair,null);
  const ref=past.get(j.seed);
  if(ref.group==='eighth')assert.deepEqual(q.alternative.rounds,ref.baseline.rounds);
  const t=q.points.nine[j.only]?.state.target;
  if(t)counts[j.only+'-'+t]=(counts[j.only+'-'+t]??0)+1;
}
console.log(counts);