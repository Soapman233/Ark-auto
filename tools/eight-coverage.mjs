// Count each opening once in its main cohort. Ban / target subsets may overlap.
import assert from 'node:assert/strict';
import {isDeepStrictEqual} from 'node:util';
import {get,put,has} from '../lib/eight-archive.mjs';
import {summarize} from '../lib/seven-route.mjs';
import {rareNames} from '../lib/eight-choice.mjs';
import {stackGoal} from '../web/bond-levels.js';

const groups=get('report-data').groups,ids=get('groups');
const main=['consecutive','eligible','restricted'];
const all=main.flatMap(k=>groups[k]),index=new Map(all.map(r=>[r.seed,r]));
assert.equal(index.size,320);
for(const k of main)assert.deepEqual(groups[k].map(r=>r.seed),ids[k]);
const seeds=rows=>rows.map(r=>r.seed);
const test={
  main:o=>o.win,hidden:o=>o.hidden,high:o=>o.hidden&&o.high.length>0,
  multi:o=>o.hidden&&o.high.length>1,cap:o=>o.hidden&&o.peak===999,
  court:o=>o.hidden&&o.effective>0&&o.skill>stackGoal.highAbove,
  rare:o=>o.hidden&&o.rare>stackGoal.highAbove,elite:o=>o.hidden&&o.elite
};
function tally(rows){
  const data={games:rows.length,selected:rows.filter(r=>r.plan).length,changed:rows.filter(r=>r.changed).length};
  data.finalBondChanges=rows.filter(r=>!isDeepStrictEqual(r.base.bonds,r.chosen.bonds)).length;
  for(const k of ['base','chosen']){
    const {wins,hidden,doubleHigh,multi,counts}=summarize(rows,k);
    data[k]={wins,hidden,doubleHigh,multi,counts};
  }
  return data;
}
function paired(rows){
  const both=rows.filter(r=>r.base.hidden&&r.chosen.hidden);
  const stats={games:both.length};
  for(const n of ['peak','second','rare','skill','effective','streak','rear',...rareNames]){
    const amount=o=>o[n]??o.bonds[n]??0;
    const total=k=>both.reduce((v,r)=>v+amount(r[k]),0);
    const pos=both.filter(r=>amount(r.chosen)>amount(r.base));
    const neg=both.filter(r=>amount(r.chosen)<amount(r.base));
    const mid=k=>both.filter(r=>amount(r[k])>=stackGoal.lowBelow).length;
    stats[n]={base:total('base'),chosen:total('chosen'),inc:seeds(pos),dec:seeds(neg)};
    if(['second','rare',...rareNames].includes(n))stats[n].atLeast200=[mid('base'),mid('chosen')];
  }
  return stats;
}
function detail(rows){
  const changes={};
  for(const [k,f] of Object.entries(test))changes[k]={
    gains:seeds(rows.filter(r=>f(r.chosen)&&!f(r.base))),
    losses:seeds(rows.filter(r=>!f(r.chosen)&&f(r.base)))};
  const combo=r=>r.unavailable.toSorted().join('、');
  const tags=f=>Object.fromEntries([...new Set(rows.flatMap(f))].sort().map(n=>[
    n,tally(rows.filter(r=>f(r).includes(n)))]));
  const item={...tally(rows),changes,paired:paired(rows),
    banned:tags(r=>r.bans),unavailable:tags(r=>r.unavailable),joint:tags(r=>[combo(r)]),
    target:tags(r=>r.target?[r.target]:[]),
    sideCandidates:tags(r=>r.options.filter(e=>e.kind==='side').map(e=>e.target))};
  assert.equal(Object.values(item.joint).reduce((v,o)=>v+o.games,0),rows.length);
  return item;
}
const result={};
for(const k of ['all',...main,'noCore','doubleDraw']){
  const rows=k==='all'?all:ids[k].map(s=>index.get(s)),o=result[k]=detail(rows);
  console.log(k,Object.keys(o.joint).length,'combinations',o.selected,'selected',o.changed,'changed',
    'doubles',o.changes.hidden,'high',o.changes.high);
}
put('coverage',result);
if(has('extra-data')){
  const {extra}=get('extra-data').groups;
  assert.equal(extra.length,128);
  assert.ok(extra.every(r=>!index.has(r.seed)&&!r.missing.length));
  put('extra-coverage',detail(extra));
}