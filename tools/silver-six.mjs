// Sixth pass. Only development games are opened during preparation and selection.
import assert from 'node:assert/strict';
import {writeFileSync} from 'node:fs';
import {tempo,read,redirect,finishing} from '../lib/silver-archive.mjs';
import {previous,allHistory,early,reached,sixthFile,get,put,has,freeze} from '../lib/silver-six-archive.mjs';
import {startPlan,delayPlan,resumePlan,releaseCourt} from '../lib/silver-policy.mjs';
import {entryFeatures,followFeatures,openSix,delaySix,followSix,bossRule,bossSix} from '../lib/silver-six.mjs';
import {supportFeatures} from '../lib/silver-endgame.mjs';
import {outcome,describe} from '../lib/silver-results.mjs';
import {stackGoal as goal} from '../web/bond-levels.js';
import {checkHoldout,validateRanker} from '../lib/bond-ranker.mjs';
import {version} from '../lib/study.mjs';
import {runBatch,config} from '../lib/alpha-batch.mjs';
import {guardRule} from '../lib/bond-evaluation.mjs';


const features={collect:[...previous.collect.features,'roomForMon','potential','bundle'],
  build:[...previous.build.features,'closing'],support:supportFeatures};
const rule=phase=>'silver-six-v1-'+phase+'-'+guardRule(tempo).split('-').at(-1);
const archive=allHistory();
const trainGroups=['train','eligible','prior','fifth'];
const training=[...archive.values()].filter(p=>trainGroups.includes(p.group));
const validation=[...archive.values()].filter(p=>!trainGroups.includes(p.group));
const ids=ps=>ps.map(p=>p.seed);
assert.equal(training.length,1008);
assert.equal(validation.length,512);
const skip={take:false,score:null};
function branch(p,k){
  if(k==='support')return get('support/'+p.seed);
  if(k==='delay')return (p.group==='fifth'?get:read)('delay/'+p.seed);
  if(k==='position')return read((p.group==='fifth'?'diagnosis/finish-':'finish/')+p.seed);
  throw Error('未知分支 '+k);
}
function historyPair(p){
  const base=outcome(p.baseline),full=outcome(p.alternative),stop=p.stopped?outcome(p.stopped):full;
  if(!early(p))return {seed:p.seed,d:p.decision,base,old:base};
  const q=redirect(p)?branch(p,'delay'):null;
  const u=reached(p)?branch(p,'support'):null;
  const f=finishing(p)?branch(p,'position'):null;
  for(const row of [q,u,f].filter(Boolean)){
    assert.equal(row.seed,p.seed);
    assert.deepEqual(row.decision,p.decision);
  }
  const state=u?.points.endgame,level=q?.points.level;
  const {micro,handoff}=state?bossRule(state):{};
  const support=u?outcome(u.alternative):null,position=f?outcome(f.alternative):null;
  const normal=micro?position:full,delayed=q?outcome(q.alternative):null;
  assert.ok(normal);
  const old=!startPlan(previous,p.decision).take?base:delayPlan(previous,level).take?delayed:
    resumePlan(previous,p.review).take?normal:stop;
  return {seed:p.seed,d:p.decision,base,old,stop,review:p.review,level,state,delayed,full,
    support,position,normal,fixed:handoff&&!micro?support:normal};
}
function target(o){
  return {win:o.wins,hiddenCleared:o.hidden,total:o.total,high:o.p.high,capped:o.p.capped,peak:o.p.peak,
    courtRounds:o.effectiveRounds,courtPeak:o.effective?o.skill:0};
}
function prepare(){
  const data={collect:[],build:[],support:[]};
  for(const g of training.filter(early)){
    const p=historyPair(g);
    const add=(k,x,a,b)=>data[k].push({seed:p.seed,x,baseline:target(a),alternative:target(b)});
    // Fixed downstream rules keep fitted networks out of their own labels.
    if(p.state)add('support',p.state.x,p.normal,p.support);
    const review=p.review?.eligible?followFeatures(p.review):null;
    if(review)add('build',review.x,p.stop,p.fixed);
    const follow=review&&(resumePlan(previous,p.review).take||review.closing)?p.fixed:p.stop;
    add('collect',entryFeatures(p.d).x,p.base,delaySix(previous,p.level).take?p.delayed:follow);
  }
  for(const k of Object.keys(data)){
    put(k+'-data',{seeds:ids(training),features:features[k],goal,rule:rule(k),rows:data[k]});
    console.log(k,data[k].length);
  }
}
function predict(model,p){
  const a=openSix(model,p.d);
  const l=delaySix(model.parent,a.take?p.level:null);
  const b=followSix(model,a.take&&!l.take?p.review:null);
  const end=bossSix(model,b.take?p.state:null);
  const chosen=!a.take?p.base:l.take?p.delayed:!b.take?p.stop:end.take?p[end.route]:p.full;
  assert.ok(chosen);
  return {...p,a,l,b,end,release:end.take,chosen};
}
const diagnostics=rows=>{
  const score=k=>describe(rows.map(r=>r[k]),rows.map(r=>r.base));
  return {base:score('base'),previous:score('old'),chosen:score('chosen'),
    collect:rows.filter(r=>r.a.take).length,delays:rows.filter(r=>r.l.take).length,
    build:rows.filter(r=>r.b.take).length,support:rows.filter(r=>r.end.route==='support').length,
    release:rows.filter(r=>r.release).length};
};
function selection(guarded=false,netsFromDisk=null){
  const nets={};
  for(const k of Object.keys(features)){
    const net=validateRanker(netsFromDisk?.[k]??get(k+'-net'),features[k]);
    assert.deepEqual(net.training.sourceSeeds,ids(training).sort((a,b)=>a-b));
    checkHoldout(net,ids(validation),rule(k),goal);
    nets[k]=net;
  }
  const valid=validation.map(historyPair);
  const candidates=[];

  for(const protect of guarded?[true,false]:[false])for(const collect of [0,0.3,0.7])for(const build of [0,0.3,0.7])for(const support of [0,0.3,0.7]){
    const policy={collect,build,support,...(guarded?{protect}:{})};
    const model={...nets,policy,parent:previous};
    const {base:b,chosen:c,collect:n,build:kept}=diagnostics(valid.map(p=>predict(model,p)));
    const ok=n>0&&kept>0&&c.wins>=b.wins&&c.hidden>=b.hidden&&c.high>=b.high;
    candidates.push({policy,ok,collect:n,build:kept,wins:c.wins,hidden:c.hidden,high:c.high,
      hiddenHigh:c.hiddenHigh,effective:c.effectiveHidden,skill:c.effectiveHiddenHigh,
      capped:c.effectiveHiddenCapped,mean:c.meanPeak});
  }
  const best=candidates.toSorted((a,b)=>b.ok-a.ok||b.capped-a.capped||b.skill-a.skill||
    b.hidden-a.hidden||b.hiddenHigh-a.hiddenHigh||b.effective-a.effective||b.high-a.high||b.mean-a.mean||
    a.collect-b.collect||b.policy.collect-a.policy.collect||b.policy.build-a.policy.build||
    b.policy.support-a.policy.support)[0];
  return {format:'silver-six-v1',parent:previous,...nets,policy:best.policy,diagnosticOnly:!best.ok,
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
  writeFileSync(sixthFile(group+'.csv'),'\uFEFF'+csv.map(r=>r.map(quote).join(',')).join('\r\n')+'\r\n');
  put(group,{policy:model.policy,diagnosticOnly:model.diagnosticOnly,seeds:ids(rows),...scores});
  console.log(group,scores.collect,scores.delays,scores.build,scores.release);
  for(const k of ['base','previous','chosen']){
    const s=scores[k];
    console.log(k,s.games,s.wins,s.hidden,s.high,s.effectiveHidden,s.effectiveHiddenHigh,s.bestSkill,s.bestPeak);
  }
}
function select(){
  const first=selection();
  freeze('selected',first);
  const model=first.diagnosticOnly?selection(true):first;
  freeze('guarded',model);
  console.log('policy',model.policy,'diagnosticOnly',model.diagnosticOnly);
  for(const [name,set] of [['train',training],['valid',validation]]){
    report(name,model,set.map(g=>predict(model,historyPair(g))));
  }
}

const cmd=process.argv[2];
if(cmd==='prepare')prepare();
else if(cmd==='select')select();
else if(cmd==='test'||cmd==='replay')await runModel(cmd);

else throw Error('用法 node tools/silver-six.mjs prepare|select|test|replay');

function checkExecution(p,q,m,historical){
  const six=m.format==='silver-six-v1',t=q.points;
  const a=six?openSix(m,p.decision):startPlan(m,p.decision);
  const l=six?delaySix(m.parent,t.level):delayPlan(m,t.level);
  const b=six?followSix(m,q.review):resumePlan(m,q.review);
  const end=six?bossSix(m,t.endgame):{route:releaseCourt(t.boss)?'position':'normal',take:releaseCourt(t.boss)};
  assert.equal(q.seed,p.seed);
  assert.deepEqual(q.decision,p.decision);
  assert.deepEqual(t.start,a);
  assert.equal(!!t.delay,l.take);
  assert.equal(!!t.release,end.route==='position');
  if(q.review)assert.deepEqual(t.resume,b);
  if(t.level)assert.deepEqual(t.pause,l);
  if(a.take){
    assert.equal(t.level?.round,redirect(p));
    if(!l.take&&p.review)assert.deepEqual(q.review,p.review);
    if(b.take&&p.actions[14]){
      if(six){
        assert.ok(t.endgame);
        assert.deepEqual(t.end,end);
      }else assert.equal(!!t.boss,!!finishing(p));
    }
  }
  const g=q.alternative;
  assert.equal(g.modelStats.actionFailures,0);
  assert.deepEqual(g.modelStats.placementFallbacks,[]);
  const until=l.take?t.level.round-1:end.take?13:0;
  const unchanged=!a.take?p.baseline:b.take?p.alternative:(p.stopped??p.alternative);
  const expected=until&&historical?branch(p,l.take?'delay':end.route).alternative:unchanged;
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
  return {a,l,b,end,release:end.take,chosen:outcome(g)};
}
async function runModel(mode){
  const model=get('guarded'),historical=mode==='replay';
  assert.deepEqual(model,selection(Object.hasOwn(model.policy,'protect'),model),'锁定权重或阈值发生变化');
  assert.equal(process.env.ARK_PLACEMENT_DEVICE??'cpu','cpu');
  assert.equal(process.env.ARK_PLACEMENT_BATCH??'1','1');
  const input=new Map(),groups={};
  if(historical){
    for(const p of archive.values()){
      if(!early(p))continue;
      const e=predict(model,historyPair(p));
      if(e.l.take||e.b.take||[80595,80512,61335,61249,76162,78561,82794,82790,63164].includes(p.seed))
        input.set(p.seed,p);
    }
    groups.historical=[...input.keys()];
  }else{
    const cfg=get('holdout/config');
    assert.equal(cfg.version,version);
    assert.deepEqual(cfg.config,config);
    assert.deepEqual(cfg.tempo,tempo);
    assert.deepEqual(cfg.consecutive,Array.from({length:64},(_,i)=>83101+i));
    assert.equal(cfg.first,84101);
    assert.equal(cfg.eligible.length,96);
    assert.ok(cfg.eligible.every((s,i)=>s>=cfg.first&&(!i||s>cfg.eligible[i-1])));
    assert.deepEqual(cfg.seeds,[...cfg.consecutive,...cfg.eligible]);
    assert.equal(new Set(cfg.seeds).size,cfg.seeds.length);
    for(const k of Object.keys(features))checkHoldout(model[k],cfg.seeds,rule(k),goal);
    for(const s of cfg.seeds){
      assert.ok(!archive.has(s));
      const p=get('holdout/'+s);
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

  // Until the first accepted offer the played control is the exact same policy.
  // Preserve all such controls in the denominator and rerun every accepted decision.
  for(const [dir,m] of historical?[['replay/',model]]:[['live/',model],['old/',previous]]){
    const seeds=[...input.keys()].filter(s=>historical||
      (m===model?openSix:startPlan)(m,input.get(s).decision).take);
    freeze(dir+'config',{model:m,seeds,version,config,tempo});
    const pending=seeds.filter(s=>!has(dir+s));
    console.log(dir,'engine checks',seeds.length,'pending',pending.length);
    if(pending.length)await runBatch(new URL('silver-conditional.mjs',import.meta.url),pending,8,q=>{
      checkExecution(input.get(q.seed),q,m,historical);
      put(dir+q.seed,q);
    },{court:true,includeOffers:true,tempo,retain:true,fifth:m});
  }
  for(const [name,subset] of Object.entries(groups)){
    const rows=subset.map(seed=>{
      const p=input.get(seed),d=p.decision,base=outcome(p.baseline),a=openSix(model,d);
      const old=historical?historyPair(p).old:startPlan(previous,d).take?
        checkExecution(p,get('old/'+seed),previous,false).chosen:base;
      const run=historical||a.take?checkExecution(p,get((historical?'replay/':'live/')+seed),model,historical):
        {a,l:skip,b:skip,end:bossSix(model,null),release:false,chosen:base};
      if(historical)assert.deepEqual(run.chosen,predict(model,historyPair(p)).chosen);
      return {seed,d,base,old,...run};
    });
    report(name,model,rows);
  }
}
