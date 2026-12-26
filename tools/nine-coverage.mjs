import assert from 'node:assert/strict';
import {get,put} from '../lib/nine-archive.mjs';
import {score,highOutside} from '../lib/nine-metrics.mjs';
import {stackLevel,stackGoal} from '../web/bond-levels.js';
import {outcome8} from '../lib/eight-choice.mjs';
import {plans} from '../lib/nine-control.mjs';

const confirm=process.argv[2]==='confirm',file=k=>(confirm?'confirm/':'')+k;
const {groups}=get(file('report-data'));
const rows=['consecutive','eligible','restricted'].flatMap(k=>groups[k]);
assert.equal(new Set(rows.map(r=>r.seed)).size,confirm?256:288);
const seen=new Set();
const compact=(group,key)=>{
  const data=score(group,key);
  const highOnly=group.filter(r=>highOutside(r[key])&&r[key].high.every(n=>!['精准','灵巧'].includes(n)));
  return {wins:data.wins,hidden:data.hidden,high:data.doubleHigh,multi:data.multi,other:data.otherHigh,
    onlyOther:highOnly.length,threshold200:data.targetMid,kept:data.targetKept,targetHigh:data.targetHigh,counts:data.counts};
};
const results=rs=>({games:rs.length,selected:rs.filter(r=>r.plan).length,trajectoryChanged:rs.filter(r=>r.trajectory).length,
  base:compact(rs,'base'),chosen:compact(rs,'chosen')});
const by=fn=>Object.fromEntries([...new Set(rows.flatMap(fn))].sort().map(k=>[k,results(rows.filter(r=>fn(r).includes(k)))]));
const bonds={},changes=[];
for(const r of rows){
  assert.ok(!seen.has(r.seed));seen.add(r.seed);
  const {base,model}=get(file('holdout/'+r.seed)).results;
  const g=base.alternative,h=model?.alternative??g;
  for(const [k,f] of [['base',g],['chosen',h]]){
    assert.deepEqual(outcome8(f),r[k]);
    for(const n of new Set(f.rounds.flatMap(row=>Object.keys(row.bonds)))){
      if(!stackLevel(n,0))continue;
      const b=bonds[n]??={};
      const o=b[k]??={seen:0,retained:0,midPlus:0,high:0,max:0,seed:null};
      if(f.rounds.some(row=>row.bonds[n]>0))o.seen++;
      if(!r[k].hidden)continue;
      const v=r[k].bonds[n]??0;
      if(v>0)o.retained++;
      if(v>=stackGoal.lowBelow)o.midPlus++;
      if(v>stackGoal.highAbove)o.high++;
      if(v>o.max){o.max=v;o.seed=r.seed;}
    }
  }
  if(r.base.hidden!==r.chosen.hidden||r.base.high.some(n=>!r.chosen.high.includes(n))||
    r.chosen.high.some(n=>!r.base.high.includes(n)))changes.push(r.seed);
}
const history={};
if(!confirm)for(const [kind,names] of Object.entries(plans)){
  const set=get('sample/config').jobs.filter(j=>j.only===kind).map(j=>{
    const p=get('sample/'+j.seed).results;
    if(!p.base.points.nine[kind])return null;
    if(kind==='open')p.core=get('core/'+j.seed).results.core;
    return {p,target:p.base.points.nine[kind].state.target};
  }).filter(Boolean);
  history[kind]={};
  for(const plan of ['base',...names]){
    const a=set.map(({p,target})=>({target,chosen:outcome8(p[plan].alternative),
      seen:p[plan].alternative.rounds.some(r=>r.bonds[target]>0)}));
    history[kind][plan]={...compact(a,'chosen'),seen:a.filter(r=>r.seen).length,games:a.length};
  }
}
const stats={all:results(rows),bonds,changes,history,plans:by(r=>[r.plan??'none']),
  targets:by(r=>r.target?[r.target]:[]),
  opportunities:Object.fromEntries([...new Set(rows.flatMap(r=>r.candidates.map(c=>c.target)))].sort().map(n=>[n,{
    considered:rows.filter(r=>r.candidates.some(c=>c.target===n)).length,
    selected:rows.filter(r=>r.plan&&r.target===n).length
  }])),unavailable:by(r=>r.unavailable),bans:by(r=>r.bans),
  joint:by(r=>[r.unavailable.toSorted().join('、')])};
assert.equal(Object.values(stats.joint).reduce((s,r)=>s+r.games,0),rows.length);
console.log(stats.all,'changes',changes);
put(file('coverage'),stats);