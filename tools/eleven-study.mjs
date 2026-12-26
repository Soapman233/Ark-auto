// Describe opportunity counts separately from promotion and from the final benchmark.
import assert from 'node:assert/strict';
import {get,put,arms} from '../lib/eleven-store.mjs';
import {outcome11} from '../lib/eleven-metrics.mjs';
import {choose,allow} from '../lib/eleven-control.mjs';
import {retained} from '../lib/ten-metrics.mjs';
const policy=get('policy'),hist=get('history'),all=[],seen=new Set();
const validation=new Map();
for(const {cycle} of hist){
  const {sample,valid,train}=get('cycles/'+cycle+'/split');
  const m=get('cycles/'+cycle+'/candidate');
  assert.ok(valid.every(s=>!train.includes(s)));
  validation.set(sample,{cycle,m});
}
for(let n=0;n<=Math.max(...validation.keys());n++){
  const dir='samples/'+n+'/';
  const c=validation.get(n);
  for(const j of get(dir+'config').jobs){
    assert.ok(!seen.has(j.seed));seen.add(j.seed);
    const r=get(dir+j.seed).results,events=r.base.points.eleven;
    const pick=c?choose(c.m,events):null;
    for(const p of arms){
      if(!events[p])continue;
      const {round,target,detail}=events[p].state;
      const a=outcome11(r.base.alternative),b=outcome11(r[p].alternative);
      const transform=o=>({hidden:o.hidden,high:o.high,layers:o.bonds[target]??0,pallas:o.pallas,rose:o.rose,
        aid:o.bonds.助力??0,sargon:o.bonds.萨尔贡??0,peak:o.peak});
      all.push({seed:j.seed,batch:n,cycle:c?.cycle??null,round,arm:p,target,detail,accepted:c?allow(c.m,p,events[p].state):null,
        picked:pick===p,base:transform(a),forced:transform(b),regressed:!retained({base:a,chosen:b})});
    }
  }
}
assert.deepEqual([...seen],policy.development);
function compare(rows){
  const measure=k=>{
    const ok=rows.map(r=>r[k]).filter(o=>o.hidden);
    const n=f=>ok.filter(f).length;
    return {clears:ok.length,anyHigh:n(o=>o.high.length),kept:n(o=>o.layers>0),
      mid:n(o=>o.layers>=200),near:n(o=>o.layers>=400),high:n(o=>o.layers>500),
      pallas:n(o=>o.pallas),rose:n(o=>o.rose),sum:ok.reduce((s,o)=>s+o.layers,0)};
  };
  return {n:rows.length,base:measure('base'),alternative:measure('forced'),
    regressions:rows.filter(r=>r.regressed).map(r=>r.seed),gains:rows.filter(r=>r.forced.hidden&&r.forced.layers>500&&r.base.layers<=500).map(r=>r.seed)};
}
const group=f=>Object.fromEntries([...new Set(all.map(f))].map(k=>{
  const subset=all.filter(r=>f(r)===k),validation=subset.filter(r=>r.cycle);
  return [k,{all:compare(subset),valid:compare(validation),suggestions:compare(validation.filter(r=>r.accepted)),
    first:compare(validation.filter(r=>r.picked))}];
}));
const pallas=all.filter(r=>r.arm==='pallas');
const level5=pallas.filter(r=>r.detail.to==='level'&&r.detail.level===5);
const data={seeds:seen.size,byArm:group(r=>r.arm),byTarget:group(r=>r.target),
  level5:compare(level5),level4:compare(pallas.filter(r=>r.detail.to==='level'&&r.detail.level===4)),
  buy:compare(pallas.filter(r=>r.detail.to==='buy')),records:all};
put('study',data);
console.log('analysis',seen.size,'openings',all.length,'interventions');
