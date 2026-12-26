import assert from 'node:assert/strict';
import {isDeepStrictEqual} from 'node:util';
import {get,put,freeze,history9,run,verify} from '../lib/nine-archive.mjs';
import {plans,features,decide} from '../lib/nine-control.mjs';
import {score,safe,target9,highOutside} from '../lib/nine-metrics.mjs';
import {outcome8} from '../lib/eight-choice.mjs';
import {validateRanker,checkHoldout} from '../lib/bond-ranker.mjs';
import {stackGoal as goal} from '../web/bond-levels.js';
import {openingAvailability} from '../lib/silver-openings.mjs';
import {version} from '../lib/study.mjs';

const kinds=Object.keys(plans);
const rule=p=>'silver-nine-v1-'+p;
function load(){
  const buckets=new Map(),rows=[];
  for(const j of get('sample/config').jobs){
    const k=j.only,pair=get('sample/'+j.seed);
    verify(j,pair,null);
    const g=pair.results,state=g.base.points.nine[k]?.state;
    if(!state)continue;
    if(k==='open'){
      const extra=get('core/'+j.seed);
      verify({...j,plans:['base','core']},extra,null);
      assert.deepEqual(extra.results.base,g.base);
      g.core=extra.results.core;
    }
    const item={seed:j.seed,kind:k,state,target:state.target,bans:g.base.alternative.bans,
      games:Object.fromEntries(Object.entries(g).map(([n,q])=>[n,q.alternative]))};
    const name=k+state.target;
    if(!buckets.has(name))buckets.set(name,[]);
    buckets.get(name).push(item);
    rows.push(item);
  }
  assert.equal(new Set(rows.map(r=>r.seed)).size,rows.length);
  for(const a of buckets.values())a.sort((u,v)=>(Math.imul(u.seed,1103515245)>>>0)-(Math.imul(v.seed,1103515245)>>>0))
    .forEach((d,i)=>d.split=i%4===2?'valid':'train');
  return rows;
}
const makeSplit=rows=>Object.fromEntries(['train','valid'].map(s=>[s,rows.filter(r=>r.split===s).map(r=>r.seed)]));
function prepare(){
  const all=load(),split=makeSplit(all);
  freeze('split',split);
  for(const k of kinds){
    const items=all.filter(d=>d.kind===k&&d.split==='train');
    for(const plan of plans[k]){
      const rows=items.map(({seed,state,games:g,target:t})=>({seed,x:state.x,
        baseline:target9(g.base,t),alternative:target9(g[plan],t)}));
      put('data/'+plan,{rule:rule(plan),goal,features:features[k],seeds:items.map(d=>d.seed),rows});
    }
    console.log(k,items.length,'train',all.filter(d=>d.kind===k&&d.split==='valid').length,'validation');
  }
}
function networks(split,excluded=[]){
  const nets={};
  for(const k of kinds)for(const p of plans[k]){
    const net=validateRanker(get('net/'+p),features[k]);
    assert.deepEqual(get('data/'+p).seeds.toSorted((a,b)=>a-b),net.training.sourceSeeds);
    assert.ok(net.training.sourceSeeds.every(s=>split.train.includes(s)));
    checkHoldout(net,[...split.valid,...excluded],rule(p),goal);
    nets[p]=net;
  }
  return nets;
}
function outcomes({games,...r}){
  return {...r,out:Object.fromEntries(Object.entries(games).map(([k,g])=>[k,outcome8(g)]))};
}
function propose(m,{out,state,...r}){
  const {plan}=decide(m,r.kind,state);
  return {...r,plan,base:out.base,chosen:out[plan??'base']};
}
const summary=rows=>({base:score(rows,'base'),chosen:score(rows,'chosen'),
  selected:rows.filter(r=>r.plan).length,changed:rows.filter(r=>!isDeepStrictEqual(r.base,r.chosen)).length});
function display(k,o){
  console.log(k,'choices',o.selected,'changed',o.changed);
  for(const s of [o.base,o.chosen])console.log([s.games,s.wins,s.hidden,s.doubleHigh,s.otherHigh,s.multi,
    s.targetKept,s.targetMid,s.targetHigh,s.targetTotal,s.otherPeak].join('/'));
}
function pick(k,rows,nets){
  const parts=['valid','train'],options=[],scores={};
  const inputs={};
  for(const s of parts){
    inputs[s]=rows.filter(r=>r.split===s&&r.kind===k);
    scores[s]=score(inputs[s].map(r=>({...r,base:r.out.base})),'base');
  }
  const rules=k==='open'?[null,'pair','source','complete']:[null,'lead','source','rare'];
  for(const rule of rules)for(let mask=0;mask<2**plans[k].length;mask++){
    const allowed=plans[k].filter((_,i)=>mask&(1<<i));
    if(!allowed.length&&rule)continue;
    for(const threshold of allowed.length?[0,.05,.15,.3,.6,1]:[0]){
      const policy={rule,threshold,allowed},option={policy,safe:true};
      for(const s of parts){
        const chosen=inputs[s].map(r=>propose({nets,policy:{[k]:policy}},r));
        const a=score(chosen,'chosen');
        option[s]={...a,selected:chosen.filter(r=>r.plan).length};
        if(!safe(chosen,a,scores[s]))option.safe=false;
      }
      options.push(option);
    }
  }
  const keys=['hidden','otherHigh','doubleHigh','multi','targetHigh','targetMid','targetKept','targetTotal','otherPeak'];
  const best=options.filter(c=>c.safe).sort((a,b)=>{
    for(const s of parts)for(const f of keys)if(a[s][f]!==b[s][f])return b[s][f]-a[s][f];
    return a.valid.selected-b.valid.selected||a.train.selected-b.train.selected||
      a.policy.allowed.length-b.policy.allowed.length||b.policy.threshold-a.policy.threshold;
  })[0];
  assert.ok(best);
  put('selection/'+k,{best,reference:scores,options});
  return best.policy;
}
function select(lock){
  const rows=load(),split=get('split');
  assert.deepEqual(split,makeSplit(rows));
  const nets=networks(split),data=rows.map(outcomes),policy={},groups={train:[],valid:[]};
  for(const k of kinds){
    policy[k]=pick(k,data,nets);
    console.log(k,policy[k]);
    for(const s of Object.keys(groups)){
      const list=data.filter(r=>r.kind===k&&r.split===s).map(d=>propose({nets,policy},d));
      groups[s].push(...list);
      display(k+' '+s,summary(list));
    }
  }
  const model={version,format:'silver-nine-v1',policy,split,nets};
  if(lock)freeze('policy',model);
  put('candidate',model);
  put('history',groups);
}
async function test(confirm=false){
  const prefix=confirm?'confirm/':'',file=k=>prefix+k;
  const model=get(file('policy')),groups=confirm?{}:get('history'),past=history9();
  if(confirm){
    const original=get('policy');
    assert.deepEqual(model.nets,original.nets);
    assert.deepEqual(model.policy,{open:{allowed:[],threshold:0,rule:null},mid:{...original.policy.mid,rule:'ready'}});
    for(const j of get('holdout/config').jobs)past.set(j.seed,null);
  }else assert.deepEqual(model,get('candidate'));
  assert.deepEqual(model.split,get('split'));
  assert.equal(model.version,version);
  const {consecutive,eligible,restricted,noCore,doubleDraw}=get(file('groups'));
  assert.deepEqual(consecutive,Array.from({length:128},(_,i)=>(confirm?98101:94101)+i));
  assert.deepEqual(restricted,[...noCore,...doubleDraw]);
  assert.deepEqual([eligible.length,noCore.length,doubleDraw.length],confirm?[48,40,40]:[64,48,48]);
  const sets={consecutive,eligible,restricted},seeds=Object.values(sets).flat();
  assert.equal(new Set(seeds).size,confirm?256:288);
  for(const s of seeds)assert.ok(!past.has(s));
  assert.deepEqual(model.nets,networks(model.split,seeds));
  const jobs=seeds.map(seed=>({seed,plans:['base','model']}));
  await run(file('holdout'),jobs,model);
  const pools=new Map((await openingAvailability(seeds)).map(p=>[p.seed,p]));
  const bySeed=new Map();
  for(const j of jobs){
    const pair=get(file('holdout/'+j.seed));
    verify(j,pair,model);
    const q=pair.results.model??pair.results.base;
    const candidates=Object.entries(q.points.nine).map(([k,e])=>({kind:k,...decide(model,k,e.state),target:e.state.target}));
    const selected=candidates.find(c=>c.plan)??candidates[0];
    const base=pair.results.base.alternative,chosen=q.alternative;
    const {eligible:allFour,bans,unavailable,missing}=pools.get(j.seed);
    assert.deepEqual(bans,base.bans);
    assert.deepEqual(bans,chosen.bans);
    if(eligible.includes(j.seed))assert.ok(allFour);
    if(restricted.includes(j.seed))assert.ok(!allFour);
    if(noCore.includes(j.seed))assert.ok(unavailable.includes('莱塔尼亚'));
    if(doubleDraw.includes(j.seed))assert.ok(!unavailable.includes('莱塔尼亚')&&bans.includes('精准')&&bans.includes('奥术'));
    bySeed.set(j.seed,{seed:j.seed,bans,unavailable,missing,candidates,split:'test',kind:selected?.kind??null,
      plan:selected?.plan??null,target:selected?.target??null,base:outcome8(base),chosen:outcome8(chosen),
      trajectory:!isDeepStrictEqual(base.rounds,chosen.rounds)});
  }
  const result={};
  for(const [k,ids] of Object.entries({...sets,noCore,doubleDraw,all:seeds})){
    const rows=ids.map(s=>bySeed.get(s));
    if(Object.hasOwn(sets,k))groups[k]=rows;
    const changes=f=>({gained:rows.filter(r=>!f(r.base)&&f(r.chosen)).map(r=>r.seed),
      lost:rows.filter(r=>f(r.base)&&!f(r.chosen)).map(r=>r.seed)});
    result[k]={...summary(rows),other:changes(highOutside),high:changes(o=>o.hidden&&o.high.length),
      multi:changes(o=>o.hidden&&o.high.length>=2),clear:changes(o=>o.hidden),
      combinations:new Set(rows.map(r=>r.unavailable.toSorted().join('、'))).size};
    display(k,result[k]);
  }
  put(file('summary'),result);
  put(file('report-data'),{groups});
}
const cmd=process.argv[2];
if(cmd==='prepare')prepare();
else if(['preview','select'].includes(cmd))select(cmd==='select');
else if(cmd==='test'||cmd==='confirm')await test(cmd==='confirm');
else throw Error('选择 prepare、preview、select 或 test');
