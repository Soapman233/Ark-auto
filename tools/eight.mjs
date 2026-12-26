import assert from 'node:assert/strict';
import {isDeepStrictEqual} from 'node:util';
import {get,put,freeze,history8,runEight,verifyPair} from '../lib/eight-archive.mjs';
import {plans8,choose8,outcome8,target8,escapeFeatures,rareNames} from '../lib/eight-choice.mjs';
import {sideFeatures} from '../lib/eight-side.mjs';
import {eliteFeatures} from '../lib/eight-elite.mjs';
import {summarize} from '../lib/seven-route.mjs';
import {validateRanker,checkHoldout} from '../lib/bond-ranker.mjs';
import {stackGoal as goal} from '../web/bond-levels.js';
import {eligibleOpenings,openingAvailability} from '../lib/silver-openings.mjs';
import {version} from '../lib/study.mjs';

const kinds=Object.keys(plans8);
const features={elite:eliteFeatures,escape:escapeFeatures,side:sideFeatures};
const rule=k=>'silver-eight-v1-'+k;
const dir=k=>k==='side'?'side':'court';
const branches=(k,seed)=>get(dir(k)+'/'+seed).results;
const order=(a,b)=>(Math.imul(a,2654435761)>>>0)-(Math.imul(b,2654435761)>>>0);

function partitions(){
  const c=get('court/seeds'),buckets=get('side/seeds');
  const starts={...c,side:Object.values(buckets).flat()};
  const valid=new Set(),used=new Set();
  function assign(seeds){
    seeds.filter(s=>!used.has(s)).sort(order).forEach((s,i)=>{
      used.add(s);
      if(i%4===3)valid.add(s);
    });
  }
  // A shared opening always stays on the same side of every decision.
  assign(c.escape);assign(c.elite);
  for(const ids of Object.values(buckets))assign(ids);
  const split={};
  for(const k of kinds){
    const train=starts[k].filter(s=>!valid.has(s)),check=starts[k].filter(s=>valid.has(s));
    assert.ok(train.length&&check.length);
    split[k]={train,valid:check};
  }
  return split;
}
function prepare(){
  const split=partitions();
  freeze('split',split);
  for(const k of kinds){
    const seeds=split[k].train;
    const games=seeds.map(s=>branches(k,s));
    for(const plan of plans8[k]){
      const rows=games.map((g,i)=>{
        const {state}=g.base.points.eight[k],{target,x}=state;
        assert.deepEqual(g[plan].points.eight[k].state,state);
        return {seed:seeds[i],x,baseline:target8(g.base.alternative,target),alternative:target8(g[plan].alternative,target)};
      });
      put('data/'+plan,{goal,rule:rule(plan),features:features[k],seeds,rows});
    }
    console.log(k,seeds.length,'train',split[k].valid.length,'validation');
  }
}
function readNets(split){
  const nets={},excluded=kinds.flatMap(k=>split[k].valid);
  for(const k of kinds)for(const name of plans8[k]){
    const net=validateRanker(get('net/'+name),features[k]);
    assert.deepEqual([...split[k].train].sort((a,b)=>a-b),net.training.sourceSeeds);
    checkHoldout(net,excluded,rule(name),goal);
    nets[name]=net;
  }
  return nets;
}
function development(kind,split){
  const samples={};
  for(const part of ['train','valid'])samples[part]=split[kind][part].map(seed=>{
    const g=branches(kind,seed),base=g.base.alternative;
    const outs=Object.fromEntries(['base',...plans8[kind]].map(p=>[p,outcome8(g[p].alternative)]));
    const state=g.base.points.eight[kind].state;
    return {seed,bans:base.bans,kind,state,target:state.target,split:part,outs};
  });
  return samples;
}
function predict(model,{state,outs,...row}){
  const {plan}=choose8(model,row.kind,state);
  return {...row,plan,base:outs.base,chosen:outs[plan??'base']};
}
function score(rows,key){
  const s=summarize(rows,key),cleared=rows.filter(r=>r[key].hidden);
  const sum=fn=>cleared.reduce((v,r)=>v+fn(r[key],r),0);
  return {...s,earlyElite:sum(o=>+o.elite),second:sum(o=>o.second),rare:sum(o=>o.rare),
    rareMid:sum(o=>+(o.rare>=200)),rareHigh:sum(o=>+(o.rare>500)),secondMid:sum(o=>+(o.second>=200)),
    target:sum((o,r)=>o.bonds[r.target]??0)};
}
function safeChoice(rows,after,before){
  const lost=rows.some(({base:a,chosen:b})=>a.win&&!b.win||a.hidden&&!b.hidden||
    a.hidden&&a.peak===999&&b.peak!==999||a.hidden&&a.skill===999&&a.effective&&(!b.effective||b.skill!==999));
  return !lost&&['doubleHigh','multi','kinds','courtCap','courtHigh']
    .every(k=>after[k]>=before[k]);
}
const rules={elite:[null,'partial','control'],escape:[null,'low','cover'],side:[null,'rare','pair','develop']};
function selectStage(kind,nets,data){
  const ref={},candidates=[];
  for(const part of ['train','valid'])ref[part]=score(data[part].map(d=>({base:d.outs.base,target:d.target})),'base');
  for(const rule of rules[kind])for(const allowed of [[],...[...plans8[kind]].map(p=>[p]),plans8[kind]])
    for(const limit of (allowed.length?[0,0.05,0.2,0.5,1]:[0])){
      const policy={allowed,limit,rule},model={nets,policy:{[kind]:policy}};
      let safe=true;
      const candidate={policy};
      for(const part of ['train','valid']){
        const rows=data[part].map(d=>predict(model,d));
        const after=score(rows,'chosen');
        candidate[part]={...after,selected:rows.filter(r=>r.plan).length};
        if(!safeChoice(rows,after,ref[part]))safe=false;
      }
      candidates.push({...candidate,safe});
    }
  const keys={elite:['hidden','courtCap','courtHigh','earlyElite','doubleHigh','effective','skill'],
    escape:['hidden','wins','courtHigh','doubleHigh','effective','rear','skill'],
    side:['hidden','multi','doubleHigh','rareHigh','rareMid','secondMid','target','second','rare','peak']}[kind];
  const selected=candidates.filter(c=>c.safe).sort((a,b)=>{
    for(const part of ['valid','train'])for(const k of keys){
      if(b[part][k]!==a[part][k])return b[part][k]-a[part][k];
    }
    return a.valid.selected-b.valid.selected||a.train.selected-b.train.selected||
      a.policy.allowed.length-b.policy.allowed.length||b.policy.limit-a.policy.limit;
  })[0];
  assert.ok(selected);
  return {ref,candidates,selected};
}
function display(label,rows){
  const summary={base:score(rows,'base'),chosen:score(rows,'chosen'),
    plans:rows.filter(r=>r.plan).length,changed:rows.filter(r=>!isDeepStrictEqual(r.chosen,r.base)).length};
  console.log(label,rows.length,'plans',summary.plans,'outcome changes',summary.changed);
  for(const o of [summary.base,summary.chosen]){
    console.log([o.wins,o.hidden,o.doubleHigh,o.multi,o.earlyElite,o.courtHigh,o.effective,o.rareMid,o.rare,o.second].join('/'));
  }
  return summary;
}
function select(lock){
  const split=get('split'),policy={},groups={},nets=readNets(split);
  assert.deepEqual(split,partitions());
  for(const k of kinds){
    const data=development(k,split),audit=selectStage(k,nets,data);
    policy[k]=audit.selected.policy;
    put('selection/'+k,audit);
    console.log(k,policy[k]);
    groups[k]=[];
    for(const part of ['train','valid']){
      const rows=data[part].map(h=>predict({nets,policy},h));
      display(k+' '+part,rows);
      groups[k].push(...rows);
    }
  }
  const model={format:'silver-eight-v1',version,split,policy,nets};
  if(lock)freeze('policy',model);
  put('candidate',model);
  put('history',groups);
}

const cmd=process.argv[2];
if(cmd==='prepare')prepare();
else if(cmd==='select'||cmd==='preview')select(cmd==='select');
else if(cmd==='test')await test();
else if(cmd==='extra')await extra();
else throw Error('需要选择 prepare、preview、select、test 或 extra');

function decisions(q,model){
  return Object.entries(q.points.eight).map(([kind,e])=>{
    const choice=choose8(model,kind,e.state);
    return {kind,plan:choice.plan,target:e.state.target,round:e.state.round};
  }).sort((a,b)=>a.round-b.round);
}
function evaluate(pair,model){
  const {base,model:chosen}=pair.results;
  const first=decisions(base,model);
  assert.equal(first.some(e=>e.plan),!!chosen);
  if(chosen)for(const [kind,event] of Object.entries(chosen.points.eight)){
    const {state,...decision}=event;
    assert.deepEqual(decision,choose8(model,kind,state));
  }
  const actual=chosen?decisions(chosen,model):first;
  const interventions=actual.filter(e=>e.plan);
  const primary=interventions[0]??actual[0];
  const g=base.alternative,h=chosen?.alternative??g;
  assert.deepEqual(g.bans,h.bans);
  return {seed:pair.seed,bans:g.bans,split:'test',kind:primary?.kind??null,
    plan:interventions.map(e=>e.plan).join('+')||null,target:primary?.target??null,interventions,
    options:actual,changed:!isDeepStrictEqual(g.rounds,h.rounds),base:outcome8(g),chosen:outcome8(h)};
}
async function test(){
  const model=get('policy');
  assert.deepEqual(model,get('candidate'));
  assert.deepEqual(model.nets,readNets(model.split));
  assert.equal(model.version,version);
  assert.deepEqual(model.split,partitions());
  const {consecutive,eligible,restricted,noCore,doubleDraw}=get('groups');
  assert.deepEqual(consecutive,Array.from({length:128},(_,i)=>88101+i));
  assert.deepEqual(restricted,[...noCore,...doubleDraw]);
  assert.deepEqual([eligible.length,noCore.length,doubleDraw.length],[128,32,32]);
  const sets={consecutive,eligible,restricted};
  const seeds=Object.values(sets).flat(),past=history8();
  assert.equal(seeds.length,320);
  assert.equal(new Set(seeds).size,seeds.length);
  for(const s of seeds)assert.ok(!past.has(s));
  for(const [name,net] of Object.entries(model.nets))checkHoldout(net,seeds,rule(name),goal);
  const audit=get('combined/audit').summary;
  assert.deepEqual(audit.policy,model.policy);
  assert.deepEqual(audit.losses,[]);
  const jobs=seeds.map(seed=>({seed,plans:['base','model']}));
  await runEight('holdout',jobs,model);
  const groups=get('history'),summary={},records=new Map();
  for(const j of jobs){
    const pair=get('holdout/'+j.seed);
    verifyPair(j,pair);
    records.set(j.seed,evaluate(pair,model));
  }
  for(const [k,ids] of Object.entries(sets)){
    groups[k]=ids.map(s=>records.get(s));
    summary[k]=display(k,groups[k]);
  }
  for(const [k,ids] of Object.entries({noCore,doubleDraw}))
    summary[k]=display(k,ids.map(s=>records.get(s)));
  const pools=await openingAvailability(seeds);
  for(const p of pools){
    const r=records.get(p.seed);
    assert.deepEqual(r.bans,p.bans);
    if(eligible.includes(p.seed))assert.ok(p.eligible);
    if(sets.restricted.includes(p.seed))assert.ok(!p.eligible);
    if(noCore.includes(p.seed))assert.ok(p.unavailable.includes('莱塔尼亚'));
    if(doubleDraw.includes(p.seed))assert.ok(!p.unavailable.includes('莱塔尼亚')&&p.bans.includes('精准')&&p.bans.includes('奥术'));
    r.missing=p.missing;r.unavailable=p.unavailable;
  }
  put('summary',summary);
  put('report-data',{groups});
}


// Replicate the four-person public-pool cohort after the original test.
// Keep it isolated from all selection, training, and original test totals.
async function extra(){
  const model=get('policy');
  assert.deepEqual(model,get('candidate'));
  assert.deepEqual(model.nets,readNets(model.split));
  assert.equal(model.version,version);
  const test=get('holdout/config');
  assert.deepEqual(test.options.eight.model,model);
  const past=history8(),seen=new Set(test.jobs.map(j=>j.seed));
  const seeds=await eligibleOpenings(92101,128);
  for(const seed of seeds)assert.ok(!past.has(seed)&&!seen.has(seed));
  for(const [name,net] of Object.entries(model.nets))checkHoldout(net,seeds,rule(name),goal);
  const jobs=seeds.map(seed=>({seed,plans:['base','model']}));
  await runEight('extra',jobs,model);
  const rows=[];
  for(const pool of await openingAvailability(seeds)){
    const pair=get('extra/'+pool.seed);
    verifyPair({seed:pool.seed},pair);
    const row=evaluate(pair,model);
    assert.ok(pool.eligible);
    assert.deepEqual(row.bans,pool.bans);
    rows.push({...row,missing:pool.missing,unavailable:pool.unavailable});
  }
  assert.deepEqual(rows.map(r=>r.seed),seeds);
  put('extra-summary',display('extra',rows));
  put('extra-data',{groups:{extra:rows}});
}
