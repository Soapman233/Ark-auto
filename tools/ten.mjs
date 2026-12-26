import assert from 'node:assert/strict';
import {isDeepStrictEqual as same} from 'node:util';
import {get,put,freeze,history10,run,verify} from '../lib/ten-archive.mjs';
import {names,trainable,later,features,firstChoice} from '../lib/ten-choice.mjs';
import {target9,highOutside} from '../lib/nine-metrics.mjs';
import {outcome8} from '../lib/eight-choice.mjs';
import {summary10,retained} from '../lib/ten-metrics.mjs';
import {validateRanker,checkHoldout} from '../lib/bond-ranker.mjs';
import {stackGoal as goal} from '../web/bond-levels.js';
import {openingAvailability} from '../lib/silver-openings.mjs';
import {version} from '../lib/study.mjs';

const rule=p=>'silver-ten-v1-'+p;
function load(){
  const selection=get('selection'),rows=[];
  assert.deepEqual(get('sample/config').jobs,selection.jobs);
  assert.equal(new Set(selection.jobs.map(j=>j.seed)).size,selection.jobs.length);
  for(const j of selection.jobs){
    const a=get('sample/'+j.seed),b=get('extended/'+j.seed);
    verify(j,a,null);
    verify({...j,plans:['base',...later]},b,null);
    const ref=structuredClone(b.results.base);
    for(const k of later)delete ref.points.ten[k];
    assert.deepEqual(ref,a.results.base);
    const games=Object.fromEntries(Object.entries({...a.results,...b.results}).map(([p,q])=>[p,q.alternative]));
    const events=b.results.base.points.ten;
    assert.deepEqual(Object.keys(games).sort(),['base',...Object.keys(events)].sort());
    rows.push({seed:j.seed,games,events,target:j.target});
  }
  for(const t of names)rows.filter(r=>r.target===t)
    .sort((a,b)=>(Math.imul(a.seed,1103515245)>>>0)-(Math.imul(b.seed,1103515245)>>>0))
    .forEach((d,i)=>d.split=i%4===2?'valid':'train');
  return rows;
}
const makeSplit=rows=>Object.fromEntries(['train','valid'].map(s=>[s,rows.filter(r=>r.split===s).map(r=>r.seed)]));
function prepare(){
  const all=load(),split=makeSplit(all);
  freeze('split',split);
  for(const p of trainable){
    const items=all.filter(r=>r.events[p]);
    const validation=items.filter(r=>r.split==='valid').length;
    const rows=items.filter(r=>r.split==='train').map(({seed,events,games:g})=>{
      const {x,target}=events[p].state;
      assert.ok(names.includes(target));
      return {seed,x,baseline:target9(g.base,target),alternative:target9(g[p],target)};
    });
    const eligible=rows.length>=8&&validation>=3;
    put('data/'+p,{rule:rule(p),goal,features,seeds:rows.map(r=>r.seed),rows,eligible,validation});
    console.log(p,rows.length,'train',validation,'validation',eligible);
  }
}
function networks(split,excluded=[]){
  const nets={};
  for(const p of trainable){
    const d=get('data/'+p);
    if(!d.eligible)continue;
    const net=validateRanker(get('net/'+p),features);
    assert.deepEqual(d.seeds.toSorted((a,b)=>a-b),net.training.sourceSeeds);
    assert.ok(net.training.sourceSeeds.every(s=>split.train.includes(s)));
    checkHoldout(net,[...split.valid,...excluded],rule(p),goal);
    nets[p]=net;
  }
  return nets;
}


function diagnostics(){
  const result=[];
  for(const j of get('diagnostic/config').jobs){
    const pair=get('diagnostic/'+j.seed);
    verify(j,pair,null);
    const {base,protect}=pair.results;
    if(!protect)return false;
    const a=outcome8(base.alternative),b=outcome8(protect.alternative);
    const {target,layers,card}=base.points.ten.protect.state;
    result.push({seed:j.seed,target,layers,card,base:a,chosen:b,attempts:protect.actions[15].tenProtect.length});
  }
  put('guard',result);
  return result.length===2&&result.every(r=>retained(r)&&r.chosen.hidden&&r.chosen.high.includes(r.target));
}
function project(row,plan){
  const {seed,events,out,changed,split}=row;
  return {seed,plan,split,target:events[plan]?.state.target??null,
    base:out.base,chosen:out[plan??'base'],trajectory:!!changed[plan]};
}
function rank(a,b){
  for(const s of ['valid','train']){
    for(const k of ['hidden','rareHigh','otherHigh','doubleHigh','multi','courtCap','rareNear','rareMid','rareTotal','otherPeak']){
      const d=b[s].chosen[k]-a[s].chosen[k];
      if(d)return d;
    }
  }
  return a.valid.selected-b.valid.selected||a.train.selected-b.train.selected;
}
function assess(data,model){
  const rows=data.map(r=>project(r,firstChoice(model,r.events)));
  const r={policy:model.policy};
  for(const s of ['valid','train']){
    const part=rows.filter(o=>o.split===s);
    if(part.some(u=>!retained(u)))return null;
    const a=summary10(part);
    if(['rareNear','rareMid','rareTotal','courtCap'].some(k=>a.chosen[k]<a.base[k]))return null;
    r[s]=a;
  }
  return r;
}
function select(){
  const rows=load(),split=get('split');
  assert.deepEqual(split,makeSplit(rows));
  const nets=networks(split),protect=diagnostics(),data=rows.map(({games,...r})=>({...r,
    changed:Object.fromEntries(Object.entries(games).map(([p,g])=>[p,!same(g.rounds,games.base.rounds)])),
    out:Object.fromEntries(Object.entries(games).map(([p,g])=>[p,outcome8(g)]))}));
  const disabled=Object.fromEntries(trainable.map(p=>[p,null]));
  const evaluate=policy=>assess(data,{nets,policy,protect});
  let current=evaluate(disabled);
  assert.ok(current);
  // Greedy forward selection. Re-evaluate the first chronological choice of
  // the whole policy, not a sum of gains on overlapping examples.
  const history=[],remaining=new Set(Object.keys(nets));
  while(remaining.size){
    const proposals=[];
    for(const p of remaining)for(const rule of [null,'key','combo','lead','safe']){
      for(const limit of [0,.05,.15,.3,.6,1]){
        const result=evaluate({...current.policy,[p]:{rule,limit}});
        if(result&&result.valid.selected>0)proposals.push({p,...result});
      }
    }
    const best=proposals.sort(rank)[0];
    if(!best||rank(best,current)>=0)break;
    current=best;
    remaining.delete(best.p);
    history.push(best);
  }
  const model={version,format:'silver-ten-v1',nets,policy:current.policy,protect,split};
  put('ranking',{current,history});
  freeze('policy',model);
  console.log('guard',protect,'policy',model.policy);
  for(const s of ['valid','train']){
    const list=data.filter(r=>r.split===s).map(r=>project(r,firstChoice(model,r.events)));
    display(s,summary10(list));
    put('history/'+s,list);
  }
}
function display(k,r){
  console.log(k,'selected',r.selected,'changed',r.changed,'lost',r.regressions);
  for(const s of [r.base,r.chosen])console.log([s.games,s.wins,s.hidden,s.doubleHigh,s.otherHigh,
    s.multi,s.courtCap,s.rareMid,s.rareNear,s.rareHigh,s.rareTotal].join('/'));
}

async function test(){
  const model=get('policy'),groups={},past=history10();
  assert.deepEqual(model.split,get('split'));
  assert.deepEqual(model.policy,get('ranking').current.policy);
  assert.equal(model.protect,diagnostics());
  assert.equal(model.version,version);
  const {consecutive,eligible,restricted,noCore,doubleDraw}=get('groups');
  assert.deepEqual(consecutive,Array.from({length:128},(_,i)=>105101+i));
  assert.deepEqual(restricted,[...noCore,...doubleDraw]);
  assert.deepEqual([eligible.length,noCore.length,doubleDraw.length],[64,48,48]);
  const sets={consecutive,eligible,restricted},seeds=Object.values(sets).flat();
  assert.equal(new Set(seeds).size,288);
  for(const s of seeds)assert.ok(!past.has(s));
  assert.deepEqual(model.nets,networks(model.split,seeds));
  const jobs=seeds.map(seed=>({seed,extended:true,plans:['base','model']}));
  await run('holdout',jobs,model);
  const pools=new Map((await openingAvailability(seeds)).map(p=>[p.seed,p]));
  const bySeed=new Map();
  for(const j of jobs){
    const pair=get('holdout/'+j.seed);
    verify(j,pair,model);
    const q=pair.results.model??pair.results.base;
    const events=pair.results.base.points.ten,plan=firstChoice(model,events);
    const base=pair.results.base.alternative,chosen=q.alternative;
    const {eligible:allFour,bans,unavailable,missing}=pools.get(j.seed);
    assert.deepEqual(bans,base.bans);
    assert.deepEqual(bans,chosen.bans);
    if(eligible.includes(j.seed))assert.ok(allFour);
    if(restricted.includes(j.seed))assert.ok(!allFour);
    if(noCore.includes(j.seed))assert.ok(unavailable.includes('莱塔尼亚'));
    if(doubleDraw.includes(j.seed))assert.ok(!unavailable.includes('莱塔尼亚')&&bans.includes('精准')&&bans.includes('奥术'));
    bySeed.set(j.seed,{seed:j.seed,bans,unavailable,missing,split:'test',plan,
      target:events[plan]?.state.target??null,base:outcome8(base),chosen:outcome8(chosen),
      trajectory:!same(base.rounds,chosen.rounds)});
  }
  const result={};
  for(const [k,ids] of Object.entries({...sets,noCore,doubleDraw,all:seeds})){
    const rows=ids.map(s=>bySeed.get(s));
    if(Object.hasOwn(sets,k))groups[k]=rows;
    const changes=f=>({gained:rows.filter(r=>!f(r.base)&&f(r.chosen)).map(r=>r.seed),
      lost:rows.filter(r=>f(r.base)&&!f(r.chosen)).map(r=>r.seed)});
    result[k]={...summary10(rows),other:changes(highOutside),high:changes(o=>o.hidden&&o.high.length),
      multi:changes(o=>o.hidden&&o.high.length>=2),clear:changes(o=>o.hidden),
      combinations:new Set(rows.map(r=>r.unavailable.toSorted().join('、'))).size};
    display(k,result[k]);
  }
  put('summary',result);
  put('report-data',{groups});
}

if(process.argv[2]==='prepare')prepare();
else if(process.argv[2]==='select')select();
else if(process.argv[2]==='test')await test();
else throw Error('选择 prepare、select 或 test');
