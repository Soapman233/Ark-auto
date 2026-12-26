import assert from 'node:assert/strict';
import {get,put,freeze,archive,runJobs} from '../lib/seven-archive.mjs';
import {varietyFeatures} from '../lib/bond-variety.mjs';
import {sustainFeatures} from '../lib/silver-sustain.mjs';
import {alternatives,chooseRoute,outcome7,target7,summarize} from '../lib/seven-route.mjs';
import {validateRanker,checkHoldout} from '../lib/bond-ranker.mjs';
import {stackGoal as goal} from '../web/bond-levels.js';
import {eligibleOpenings,restrictedOpenings} from '../lib/silver-openings.mjs';
import {version} from '../lib/study.mjs';

const features={court:sustainFeatures,variety:varietyFeatures};
const rule=k=>'silver-seven-v1-'+k;
const split=get('split');
const kinds=Object.keys(split);
const ids=(kind,group)=>split[kind][group];
const all=kinds.flatMap(kind=>[...ids(kind,'train'),...ids(kind,'valid')]);
assert.equal(new Set(all).size,all.length);
const branches=s=>get('branches/'+s).results;

function prepare(){
  for(const kind of kinds){
    const seeds=ids(kind,'train'),games=seeds.map(branches);
    for(const plan of alternatives[kind]){
      const k=kind+'-'+plan;
      const rows=games.map((g,i)=>{
        const route=g.base.points.route;
        assert.equal(route.kind,kind);
        assert.deepEqual(g[plan].points.route.state,route.state);
        const {x,target='灵巧'}=route.state;
        return {seed:seeds[i],x,baseline:target7(g.base.alternative,target),alternative:target7(g[plan].alternative,target)};
      });
      put('data/'+k,{goal,rule:rule(k),features:features[kind],rows,seeds});
      console.log(k,rows.length);
    }
  }
}
function readNets(){
  const nets={};
  for(const kind of kinds)for(const name of alternatives[kind]){
    const k=kind+'-'+name,m=validateRanker(get('net/'+k),features[kind]);
    assert.deepEqual([...ids(kind,'train')].sort((a,b)=>a-b),m.training.sourceSeeds);
    checkHoldout(m,ids(kind,'valid'),rule(k),goal);
    nets[k]=m;
  }
  return nets;
}
function summarizeHistory(results,split){
  const base=results.base.alternative,route=results.base.points.route;
  const {kind,state}=route;
  const outs=Object.fromEntries(Object.entries(results).map(([k,q])=>[k,outcome7(q.alternative)]));
  return {seed:base.seed,bans:base.bans,split,kind,state,target:state.target??'灵巧',outs};
}
function predict(model,h){
  const {state,outs,...r}=h,decision=chooseRoute(model,r.kind,state);
  const {plan}=decision;
  return {...r,plan,base:outs.base,chosen:outs[plan??'base']};
}
function historyData(kind){
  const data={};
  for(const part of ['train','valid'])
    data[part]=ids(kind,part).map(s=>summarizeHistory(branches(s),part));
  return data;
}
function selectPolicy(kind,nets,history){
  const candidates=[],court=kind==='court',plans=alternatives[kind];
  const ref=Object.fromEntries(Object.entries(history).map(([k,v])=>[k,summarize(v.map(h=>h.outs),'base')]));
  const customize=court?[{}, {stabilize:'relay'},{stabilize:'guard'}]:[{}, {minLayers:300},{minLayers:330},{minLayers:360}];
  for(const extra of customize)for(let mask=0;mask<(1<<plans.length);mask++){
    const allowed=plans.filter((n,i)=>mask&(1<<i));
    for(const threshold of (mask?[0,0.03,0.1,0.25,0.5]:[0])){
      const policy={allowed,threshold,...extra};
      const candidate={policy},model={policy:{[kind]:policy},nets};
      let safe=true;
      for(const part of ['train','valid']){
        const rows=history[part].map(h=>predict(model,h));
        const o=summarize(rows,'chosen'),b=ref[part];
        // Never trade a known clear or a capped success for more ordinary high stacks.
        if(rows.some(r=>r.base.hidden&&!r.chosen.hidden||r.base.win&&!r.chosen.win||
            r.base.hidden&&r.base.peak===999&&r.chosen.peak!==999)||
           o.doubleHigh<b.doubleHigh||o.multi<b.multi||o.kinds<b.kinds||
           (court&&(o.courtCap<b.courtCap||o.courtHigh<b.courtHigh||o.effective<b.effective)))safe=false;
        candidate[part]={...o,switched:rows.filter(r=>r.plan).length};
      }
      candidates.push({...candidate,safe});
    }
  }
  const priorities=court?['hidden','courtCap','courtHigh','streak','effective','rear','skill']:
    ['hidden','doubleHigh','multi','kinds','capped','peak'];
  const sorted=candidates.filter(o=>o.safe).sort((a,b)=>{
    for(const part of ['valid','train'])for(const key of priorities){
      const d=b[part][key]-a[part][key];if(d)return d;
    }
    return a.valid.switched-b.valid.switched||a.policy.allowed.length-b.policy.allowed.length||
      b.policy.threshold-a.policy.threshold;
  });
  assert.ok(sorted.length);
  return {ref,candidates,selected:sorted[0]};
}
function show(label,rows){
  const base=summarize(rows,'base'),chosen=summarize(rows,'chosen');
  console.log(label,rows.length,'plans',rows.filter(r=>r.plan).length);
  for(const g of [base,chosen])console.log(g.wins,g.hidden,g.high,g.doubleHigh,g.multi,g.counts,g.effective,g.streak,g.rear);
  return {base,chosen,switched:rows.filter(r=>r.plan).length};
}
function select(){
  const nets=readNets(),policy={},groups={};
  for(const kind of kinds){
    const hist=historyData(kind);
    const scored=selectPolicy(kind,nets,hist);
    policy[kind]=scored.selected.policy;
    console.log(kind,policy[kind]);
    put('selection/'+kind,scored);
    const rows=[...hist.train,...hist.valid].map(h=>predict({nets,policy},h));
    groups[kind]=rows;
    for(const part of ['train','valid'])show(kind+' '+part,rows.filter(r=>r.split===part));
  }
  const model={format:'seven-v1',version,policy,nets,split};
  freeze('policy',model);
  put('history',groups);
}

const cmd=process.argv[2];
if(cmd==='prepare')prepare();
else if(cmd==='select')select();
else if(cmd==='test'||cmd==='stress')await test(cmd==='stress');
else throw Error('需要选择 prepare、select、test 或 stress');

async function test(stress){
  const model=get('policy');
  assert.deepEqual(model.nets,readNets());
  assert.deepEqual(model.split,split);
  assert.equal(model.version,version);
  for(const k of kinds)
    assert.deepEqual(model.policy[k],selectPolicy(k,model.nets,historyData(k)).selected.policy);
  const dir=stress?'stress':'holdout';
  const groups=stress?await restrictedOpenings(87101,48):{consecutive:Array.from({length:128},(_,i)=>85101+i),eligible:await eligibleOpenings(86101,96)};
  const seeds=Object.values(groups).flat();
  assert.equal(new Set(seeds).size,seeds.length);
  const previous=archive();
  for(const s of seeds)assert.ok(!previous.has(s));
  for(const [k,m] of Object.entries(model.nets))checkHoldout(m,seeds,rule(k),goal);
  if(stress){
    const old=new Set(Object.values(get('test-groups')).flat());
    for(const seed of seeds)assert.ok(!old.has(seed));
  }
  freeze(stress?'stress-groups':'test-groups',groups);
  const jobs=seeds.map(seed=>({seed,plans:['base','model'],skip:true,...(stress?{skipUnchanged:true}:{})}));
  await runJobs(dir,jobs,model);
  const report=stress?{}:get('history'),summary={};
  for(const [group,list] of Object.entries(groups)){
    const rows=list.map(seed=>{
      const {results:{base,model:q}}=get(dir+'/'+seed);
      assert.equal(base.alternative.seed,seed);
      const route=base.points.route;
      const {kind,state}=route??{};
      const choice=route?chooseRoute(model,kind,state):{plan:null};
      if(route&&(!stress||choice.plan))assert.deepEqual(q.points.route,{kind,state,...choice});
      else assert.ok(!q);
      const g=base.alternative,h=q?.alternative??g;
      assert.deepEqual(h.bans,g.bans);
      if(!choice.plan)assert.deepEqual(h.rounds,g.rounds);
      const target=kind==='court'?'灵巧':state?.target??null;
      return {seed,bans:g.bans,split:'test',kind:kind??null,target,plan:choice.plan,
        base:outcome7(g),chosen:outcome7(h)};
    });
    summary[group]=show(group,rows);
    report[group]=rows;
  }
  put(stress?'stress-data':'report-data',{groups:report});
  put(stress?'stress-summary':'summary',summary);
}
