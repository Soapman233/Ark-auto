// Fifth pass. Model fitting reads history only. A committed selection is
// checked against historical selection scores before running either test.
import assert from 'node:assert/strict';
import {writeFileSync} from 'node:fs';
import {history,prev,tempo,home,read,save,exists,frozen,redirect,finishing} from '../lib/silver-archive.mjs';
import {levelFeatures} from '../lib/silver-checkpoints.mjs';
import {startPlan,delayPlan,resumePlan,openState,delayRisk,resumeState,releaseCourt} from '../lib/silver-policy.mjs';
import {collectDecision,buildDecision} from '../lib/silver-decisions.mjs';
import {outcome,describe} from '../lib/silver-results.mjs';
import {stackGoal as goal} from '../web/bond-levels.js';
import {checkHoldout,validateRanker} from '../lib/bond-ranker.mjs';
import {version} from '../lib/study.mjs';
import {runBatch,config} from '../lib/alpha-batch.mjs';
import {guardRule} from '../lib/bond-evaluation.mjs';

const features={collect:[...prev.collect.features,'earlyMon'],level:levelFeatures,build:[...prev.build.features,'fourthShop']};
const rule=phase=>'silver-check-v1-'+phase+'-'+guardRule(tempo).split('-').at(-1);
const archive=history();
const training=[...archive.values()].filter(p=>['train','eligible','prior'].includes(p.group));
const validation=[...archive.values()].filter(p=>!['train','eligible','prior'].includes(p.group));
const ids=ps=>ps.map(p=>p.seed);
assert.equal(archive.size,1360);
assert.equal(training.length,848);
const early=p=>!!p.decision&&p.decision.round<=9;
function previous(p){
  if(!collectDecision(prev,p.decision).take)return p.baseline;
  return buildDecision(prev,p.review).take?p.alternative:(p.stopped??p.alternative);
}
function historyPair(p){
  const base=outcome(p.baseline),old=outcome(previous(p));
  const alt=outcome(p.alternative),stop=p.stopped?outcome(p.stopped):alt;
  const q=redirect(p)?read('delay/'+p.seed):null;
  const f=finishing(p)?read('finish/'+p.seed):null;
  for(const branch of [q,f].filter(Boolean)){
    assert.equal(branch.seed,p.seed);
    assert.deepEqual(branch.decision,p.decision);
  }
  const release=releaseCourt(f?.points.boss);
  return {seed:p.seed,d:p.decision,base,old,stop,review:p.review,level:q?.points.level,
    delayed:q?outcome(q.alternative):null,full:release?outcome(f.alternative):alt,release};
}
function target(o){
  return {win:o.wins,hiddenCleared:o.hidden,total:o.total,high:o.p.high,capped:o.p.capped,peak:o.p.peak,
    courtRounds:o.effectiveRounds,courtPeak:o.effective?o.skill:0};
}
function prepare(){
  const data={collect:[],level:[],build:[]};
  for(const g of training.filter(early)){
    const p=historyPair(g);
    const add=(k,x,a,b)=>data[k].push({seed:p.seed,x,baseline:target(a),alternative:target(b)});
    const state=p.review?.eligible?resumeState(p.review):null;
    // Fixed downstream decisions prevent a trained net from labeling its own inputs.
    const follow=state?.fast||state?.developing?p.full:p.stop;
    if(state)add('build',state.x,p.stop,p.full);
    if(p.level)add('level',p.level.x,follow,p.delayed);
    const collect=p.level&&delayRisk(p.level)?p.delayed:follow;
    add('collect',openState(p.d).x,p.base,collect);
  }
  for(const k of Object.keys(data)){
    save(k+'-data',{seeds:ids(training),features:features[k],goal,rule:rule(k),rows:data[k]});
    console.log(k,data[k].length);
  }
}
function predict(model,p){
  const a=startPlan(model,p.d);
  const l=delayPlan(model,a.take?p.level:null);
  const b=resumePlan(model,a.take&&!l.take?p.review:null);
  return {...p,a,l,b,release:b.take&&p.release,
    chosen:!a.take?p.base:l.take?p.delayed:b.take?p.full:p.stop};
}
const diagnostics=rows=>{
  const score=k=>describe(rows.map(r=>r[k]),rows.map(r=>r.base));
  return {base:score('base'),previous:score('old'),chosen:score('chosen'),
    collect:rows.filter(r=>r.a.take).length,delays:rows.filter(r=>r.l.take).length,
    build:rows.filter(r=>r.b.take).length,release:rows.filter(r=>r.release).length};
};
function selection(){
  const nets={};
  for(const k of Object.keys(features)){
    const net=validateRanker(read(k+'-net'),features[k]);
    assert.deepEqual(net.training.sourceSeeds,ids(training).sort((a,b)=>a-b));
    checkHoldout(net,ids(validation),rule(k),goal);
    nets[k]=net;
  }
  const valid=validation.map(historyPair);
  const candidates=[];
  for(const open of [0,0.25,0.5,1])for(const protect of [false,true])
    for(const delay of [0,0.25,1])for(const resume of [0,0.5,1]){
      const policy={open,protect,delay,resume};
      const {base:b,chosen:c,collect,delays,build}=diagnostics(valid.map(p=>predict({...nets,policy},p)));
      const ok=collect>0&&build>0&&c.wins>=b.wins&&c.hidden>=b.hidden&&c.high>=b.high;
      candidates.push({policy,ok,collect,delays,build,wins:c.wins,hidden:c.hidden,high:c.high,
        hiddenHigh:c.hiddenHigh,effective:c.effectiveHidden,skill:c.effectiveHiddenHigh,
        capped:c.effectiveHiddenCapped,mean:c.meanPeak});
    }
  const best=candidates.toSorted((a,b)=>b.ok-a.ok||b.capped-a.capped||b.skill-a.skill||
    b.hidden-a.hidden||b.hiddenHigh-a.hiddenHigh||b.effective-a.effective||b.mean-a.mean||
    a.collect-b.collect||b.policy.open-a.policy.open||b.policy.delay-a.policy.delay||b.policy.resume-a.policy.resume)[0];
  return {format:'silver-check-v1',...nets,policy:best.policy,diagnosticOnly:!best.ok,
    train:ids(training),valid:ids(validation),candidates};
}
function report(group,model,rows){
  const scores=diagnostics(rows);
  const cols=['主线','双通','高层通关','最高盟约','最高层','高层种数','灵巧层数','银灰有效回合','身后灵巧实加','总层'];
  const values=o=>[+o.wins,+o.hidden,+o.high,o.names,o.p.peak,o.p.high,o.skill,o.effectiveRounds,o.rear,o.total];
  const csv=[['种子','首次机会','收牌分','收牌','撤回升本分','撤回升本','续阵分','续阵','首领放阵',
    ...['基线','上轮','本轮'].flatMap(k=>cols.map(c=>k+c))],
    ...rows.map(r=>[r.seed,r.d?.round,r.a.score,+r.a.take,r.l.score,+r.l.take,r.b.score,+r.b.take,+r.release,
      ...values(r.base),...values(r.old),...values(r.chosen)])];
  const quote=v=>typeof v==='string'?'"'+v.replaceAll('"','""')+'"':v;
  assert.ok(csv.every(r=>r.length===csv[0].length));
  writeFileSync(new URL(group+'.csv',home),'\uFEFF'+csv.map(r=>r.map(quote).join(',')).join('\r\n')+'\r\n');
  save(group,{policy:model.policy,diagnosticOnly:model.diagnosticOnly,seeds:ids(rows),...scores});
  console.log(group,scores.collect,scores.delays,scores.build,scores.release);
  for(const k of ['base','previous','chosen']){
    const s=scores[k];
    console.log(k,s.games,s.wins,s.hidden,s.high,s.effectiveHidden,s.effectiveHiddenHigh,s.bestSkill,s.bestPeak);
  }
}
function select(){
  const model=selection();
  frozen('selected',model);
  console.log('policy',model.policy,'diagnosticOnly',model.diagnosticOnly);
  for(const [name,set] of [['train',training],['valid',validation]]){
    report(name,model,set.map(g=>predict(model,historyPair(g))));
  }
}

const cmd=process.argv[2];
if(cmd==='prepare')prepare();
else if(cmd==='select')select();
else if(cmd==='test'||cmd==='replay')await runModel(cmd);
else if(cmd==='audit')audit();
else throw Error('用法 node tools/silver-fifth.mjs prepare|select|test|replay|audit');

function checkExecution(p,q,model,historical){
  const a=startPlan(model,p.decision),l=delayPlan(model,q.points.level);
  const b=resumePlan(model,q.review),release=releaseCourt(q.points.boss);
  assert.equal(q.seed,p.seed);
  assert.deepEqual(q.decision,p.decision);
  assert.deepEqual(q.points.start,a);
  assert.equal(!!q.points.delay,l.take);
  assert.equal(!!q.points.release,release);
  if(q.review)assert.deepEqual(q.points.resume,b);
  if(q.points.level)assert.deepEqual(q.points.pause,l);
  if(a.take){
    const first=redirect(p);
    assert.equal(q.points.level?.round,first);
    if(!l.take&&p.review)assert.deepEqual(q.review,p.review);
    if(b.take&&p.actions[14])assert.equal(!!q.points.boss,!!finishing(p));
  }
  const g=q.alternative;
  assert.equal(g.modelStats.actionFailures,0);
  assert.deepEqual(g.modelStats.placementFallbacks,[]);
  const until=!a.take?0:l.take?q.points.level.round-1:release?13:0;
  const unchanged=!a.take?p.baseline:b.take?p.alternative:(p.stopped??p.alternative);
  const expected=until&&historical?read((l.take?'delay/':'finish/')+p.seed).alternative:unchanged;
  if(!until||historical){
    for(const k of ['rounds','gains','court','total','win','hiddenCleared'])
      assert.deepEqual(g[k],expected[k],p.seed+' '+k);
  }
  if(until){
    for(const k of ['rounds','court'])
      assert.deepEqual(g[k].slice(0,until),p.alternative[k].slice(0,until));
    for(let i=1;i<=until;i++){
      assert.deepEqual(q.actions[i],p.actions[i]);
      assert.deepEqual(g.gains[i],p.alternative.gains[i]);
    }
  }
  return {seed:p.seed,d:p.decision,a,l,b,release,base:outcome(p.baseline),old:outcome(previous(p)),chosen:outcome(g)};
}

async function runModel(mode){
  const model=read('selected'),historical=mode==='replay';
  assert.deepEqual(model,selection(),'锁定权重或阈值发生变化');
  const input=new Map(),groups={};
  if(historical){
    // Known successes, the prior loss, and all actual interventions.
    for(const p of archive.values()){
      if(!early(p))continue;
      const e=predict(model,historyPair(p));
      if(e.release||e.l.take||e.b.take||[80595,80512,61335,61249,76162,78561].includes(p.seed))
        input.set(p.seed,p);
    }
    groups.historical=[...input.keys()];
  }else{
    const cfg=read('holdout/config');
    assert.equal(cfg.version,version);
    assert.deepEqual(cfg.config,config);
    assert.deepEqual(cfg.tempo,tempo);
    assert.deepEqual(cfg.consecutive,Array.from({length:64},(_,i)=>81101+i));
    assert.equal(cfg.first,82101);
    assert.equal(cfg.eligible.length,96);
    assert.ok(cfg.eligible.every((s,i)=>s>=cfg.first&&(!i||s>cfg.eligible[i-1])));
    assert.deepEqual(cfg.seeds,[...cfg.consecutive,...cfg.eligible]);
    assert.equal(new Set(cfg.seeds).size,cfg.seeds.length);
    for(const k of Object.keys(features))checkHoldout(model[k],cfg.seeds,rule(k),goal);
    for(const s of cfg.seeds){
      assert.ok(!archive.has(s));
      const p=read('holdout/'+s);
      assert.equal(p.seed,s);
      assert.equal(p.changed,!!p.decision);
      for(const g of [p.baseline,p.alternative,p.stopped].filter(Boolean)){
        assert.equal(g.seed,s);
        assert.equal(g.modelStats.actionFailures,0);
        assert.deepEqual(g.modelStats.placementFallbacks,[]);
      }
      input.set(s,p);
    }
    groups.consecutive=cfg.consecutive;
    groups.eligible=cfg.eligible;
  }
  const dir=historical?'replay/':'live/';
  const seeds=[...input.keys()].filter(s=>input.get(s).decision);
  frozen(dir+'config',{model,seeds,version,config,tempo});
  const pending=seeds.filter(s=>!exists(dir+s));
  if(pending.length)await runBatch(new URL('silver-conditional.mjs',import.meta.url),pending,8,q=>{
    checkExecution(input.get(q.seed),q,model,historical);
    save(dir+q.seed,q);
  },{court:true,includeOffers:true,tempo,retain:true,fifth:model});
  console.log('engine checks',seeds.length);
  for(const [name,subset] of Object.entries(groups)){
    const rows=subset.map(s=>{
      const p=input.get(s);
      if(p.decision)return checkExecution(p,read(dir+s),model,historical);
      assert.deepEqual(p.alternative.rounds,p.baseline.rounds);
      const base=outcome(p.baseline),skip={take:false,score:null};
      return {seed:s,d:null,a:skip,l:skip,b:skip,release:false,base,old:base,chosen:base};
    });
    report(name,model,rows);
  }
}

// With the opening and continuation nets fixed, replaying the unmodified
// stored branches isolates the two new interventions from the new weights.
function audit(){
  const m=read('selected'),cfg=read('holdout/config');
  assert.deepEqual(m,selection());
  for(const group of ['consecutive','eligible']){
    const original=[],actual=[],unassisted=[],changes=[];
    for(const s of cfg[group]){
      const p=read('holdout/'+s);
      const a=startPlan(m,p.decision);
      const ref=!a.take?p.baseline:resumePlan(m,p.review).take?p.alternative:(p.stopped??p.alternative);
      const q=p.decision?read('live/'+s):null;
      const g=q?.alternative??p.baseline;
      const phase=q?.points.delay?'level':q?.points.release?'boss':null;
      if(!phase)assert.deepEqual(g.rounds,ref.rounds);
      else changes.push({seed:s,phase,prior:outcome(ref),chosen:outcome(g)});
      original.push(outcome(p.baseline));
      unassisted.push(outcome(ref));
      actual.push(outcome(g));
    }
    assert.deepEqual(describe(actual,original),read(group).chosen);
    save(group+'-audit',{withoutInterventions:describe(unassisted,original),
      interventionEffect:describe(actual,unassisted),changes});
    console.log(group,'interventions',changes.map(r=>r.seed));
  }
}
