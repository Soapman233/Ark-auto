// Historical trajectories supply both counterfactual actions. A separate
// command freezes the two thresholds before seeing the new seed groups.
import assert from 'node:assert/strict';
import {mkdirSync,existsSync,readFileSync,writeFileSync} from 'node:fs';
import {stackGoal as goal} from '../web/bond-levels.js';
import {outcome,describe} from '../lib/silver-results.mjs';
import {extraEarly,extraLate,collectState,buildState,collectDecision,buildDecision} from '../lib/silver-decisions.mjs';
import {reviewFeatures} from '../lib/silver-review.mjs';
import {rankScore,validateRanker,checkHoldout} from '../lib/bond-ranker.mjs';
import {runBatch} from '../lib/alpha-batch.mjs';
import {version} from '../lib/study.mjs';

const root=new URL('../runs/bond-training/court-04/',import.meta.url);
const file=id=>new URL(id+'.json',root);
const read=id=>JSON.parse(readFileSync(file(id),'utf8'));
const save=(id,data)=>writeFileSync(file(id),JSON.stringify(data,null,2));
const old='../court-03/retain/',base=read(old+'train/config');
const prev=validateRanker(read(old+'selected'),base.features);
const rule=phase=>'silver-review-v1-'+phase+'-'+base.rule.split('-').at(-1);
const features={collect:[...base.features,...extraEarly],build:[...reviewFeatures,...extraLate]};
const train=['train','eligible'],valid=['valid','paired','recovery'];
const ids=groups=>groups.flatMap(group=>read(old+group+'/config').seeds);
const unique=[...ids(train),...ids(valid)];
assert.equal(new Set(unique).size,unique.length);
assert.equal(base.version,version);
const stops=read('stop/config');
assert.deepEqual(stops.features,reviewFeatures);
assert.deepEqual(stops.tempo,base.tempo);

function record(p){
  const d=p.decision;
  const scored=d&&d.round<=9;
  const control=outcome(p.baseline),full=outcome(p.alternative);
  const stop=p.stopped?outcome(p.stopped):full;
  if(p.review?.eligible&&scored)assert.ok(p.stopped,'没有停止分支 '+p.seed);
  return {seed:p.seed,d,scored,review:p.review,control,full,stop,
    old:d&&rankScore(prev,d.x)>prev.selection.threshold?full:control};
}
function history(groups){
  return groups.flatMap(group=>{
    const cfg=read(old+group+'/config');
    assert.equal(cfg.rule,base.rule);
    assert.deepEqual(cfg.tempo,base.tempo);
    assert.equal(cfg.model,null);
    return cfg.seeds.map(seed=>{
      const p=read(old+group+'/'+seed);
      assert.equal(p.seed,seed);
      if(stops.seeds.includes(seed)){
        const q=read('stop/'+seed);
        assert.deepEqual(p.decision,q.decision);
        assert.deepEqual(p.alternative.rounds.slice(0,9),q.alternative.rounds.slice(0,9));
        p.review=q.review;
        p.stopped=q.alternative;
      }else if(p.decision?.round<=9){
        assert.ok(Object.entries(p.actions).every(([r,t])=>r<10||!t.mode||t.mode==='base'));
      }
      return record(p);
    });
  });
}
function target(o){
  return {win:o.wins,hiddenCleared:o.hidden,total:o.total,high:o.p.high,capped:o.p.capped,peak:o.p.peak,
    courtRounds:o.effectiveRounds,courtPeak:o.effective?o.skill:0};
}
function prepare(){
  const games=history(train);
  for(const phase of ['collect','build']){
    const rows=[];
    for(const p of games.filter(g=>g.scored)){
      const early=phase==='collect';
      if(!early&&!p.review?.eligible)continue;
      const late=p.review?.eligible?buildState(p.review):null;
      // A fixed continuation target for opening decisions. The late net
      // is trained independently and never labels its own training rows.
      const x=early?collectState(p.d).x:late.x;
      rows.push({seed:p.seed,x,baseline:target(early?p.control:p.stop),
        alternative:target(early&&!late?.fast?p.stop:p.full)});
    }
    save(phase+'-data',{rule:rule(phase),features:features[phase],seeds:ids(train),goal,rows});
    console.log(phase,rows.length,'pairs from',games.length);
  }
}
function evaluate(pairs,model){
  const rows=pairs.map(p=>{
    const a=collectDecision(model,p.d);
    const b=buildDecision(model,a.take?p.review:null);
    const route=!a.take?'base':b.take?'build':'stop';
    return {...p,a,b,route,chosen:!a.take?p.control:b.take?p.full:p.stop,
      collectOnly:a.take?p.stop:p.control,continueAll:a.take?p.full:p.control};
  });
  const baseRows=rows.map(r=>r.control);
  const result={};
  for(const k of ['control','old','collectOnly','continueAll','chosen'])
    result[k]=describe(rows.map(r=>r[k]),baseRows);
  return {rows,result,collect:rows.filter(r=>r.a.take).length,
    reviews:rows.filter(r=>r.a.take&&r.review?.eligible).length,build:rows.filter(r=>r.b.take).length};
}
function loadNets(){
  const nets={};
  for(const key of Object.keys(features)){
    const m=validateRanker(read(key+'-net'),features[key]);
    assert.deepEqual(m.training.sourceSeeds,ids(train).sort((a,b)=>a-b));
    checkHoldout(m,ids(valid),rule(key),goal);
    nets[key]=m;
  }
  return nets;
}
function freeze(nets,pairs){
  const candidates=[];
  for(const early of [-0.5,0,0.25,0.5])for(const protect of [false,true])for(const late of [0,0.5,1]){
    const policy={early,protect,late};
    const {result:{chosen:c,control:b},collect,reviews,build}=evaluate(pairs,{...nets,policy});
    const ok=collect>0&&build>0&&c.wins>=b.wins&&c.hidden>=b.hidden&&c.high>=b.high;
    candidates.push({policy,ok,collect,reviews,build,wins:c.wins,hidden:c.hidden,high:c.high,
      hiddenHigh:c.hiddenHigh,mean:c.meanPeak,effective:c.effectiveHidden,
      skill:c.effectiveHiddenHigh,cap:c.effectiveHiddenCapped});
  }
  const best=candidates.toSorted((a,b)=>b.ok-a.ok||b.cap-a.cap||b.skill-a.skill||
    b.hidden-a.hidden||b.hiddenHigh-a.hiddenHigh||b.effective-a.effective||b.mean-a.mean||
    a.collect-b.collect||b.policy.late-a.policy.late)[0];
  return {format:'silver-review-v1',...nets,policy:best.policy,train:ids(train),valid:ids(valid),
    diagnosticOnly:!best.ok,candidates};
}
function select(){
  const pairs=history(valid),model=freeze(loadNets(),pairs);
  if(existsSync(file('selected')))assert.deepEqual(read('selected'),model,'已冻结的两阶段模型与选型不符');
  else save('selected',model);
  console.log('selected',model.policy,'diagnosticOnly',model.diagnosticOnly);
  report('train',history(train),model);
  report('valid',pairs,model);
}
function report(name,pairs,model){
  const {rows,...stats}=evaluate(pairs,model);
  // Diagnostics only. Neither ablation participates in model selection.
  const ablation=rules=>{
    let collect=0,build=0;
    const selected=rows.map(p=>{
      if(!p.scored)return p.control;
      const {ready,signal}=collectState(p.d);
      if(!(rules?signal:ready&&p.a.score>model.policy.early))return p.control;
      collect++;
      if(!p.review?.eligible)return p.stop;
      const state=buildState(p.review);
      if(!(rules?state.fast:rankScore(model.build,state.x)>model.policy.late))return p.stop;
      build++;
      return p.full;
    });
    return {collect,build,...describe(selected,rows.map(p=>p.control))};
  };
  stats.ablation={rulesOnly:ablation(true),scoresOnly:ablation(false)};
  const measure=['games','wins','hidden','high','hiddenHigh','effectiveHidden','effectiveHiddenHigh',
    'effectiveHiddenCapped','bestSkill','bestPeak'];
  const fields=['主线','双通','高层通关','最高层','高层种数','灵巧','银灰有效回合','身后灵巧实加','总层'];
  const line=o=>[+o.wins,+o.hidden,+o.high,o.p.peak,o.p.high,o.skill,o.effectiveRounds,o.rear,o.total];
  const header=['种子','首次机会','收牌评分','收牌','可复核','续阵评分','继续追阵',
    ...['基线','上一轮','收牌后停止','收牌后继续','本轮'].flatMap(k=>fields.map(f=>k+f))];
  const csv=[header,...rows.map(r=>[r.seed,r.d?.round,r.a.score,+r.a.take,+(r.a.take&&!!r.review?.eligible),
    r.b.score,+r.b.take,...[r.control,r.old,r.collectOnly,r.continueAll,r.chosen].flatMap(line)])];
  assert.ok(csv.every(row=>row.length===header.length));
  writeFileSync(new URL(name+'.csv',root),'\uFEFF'+csv.map(r=>r.join(',')).join('\r\n')+'\r\n');
  save(name,{policy:model.policy,diagnosticOnly:model.diagnosticOnly,seeds:rows.map(r=>r.seed),...stats});
  console.log(name,stats.collect,stats.reviews,stats.build);
  console.table(stats.result,measure);
  return rows;
}
function testData(){
  const model=read('selected'),cfg=read('holdout/config');
  assert.equal(model.format,'silver-review-v1');
  assert.deepEqual(cfg.tempo,base.tempo);
  assert.deepEqual(cfg.config,base.config);
  assert.equal(cfg.version,version);
  assert.equal(cfg.rule,'silver-review-v1');
  assert.deepEqual(cfg.reviewFeatures,reviewFeatures);
  assert.deepEqual(cfg.consecutive,Array.from({length:64},(_,i)=>79101+i));
  assert.equal(cfg.first,80101);
  assert.equal(cfg.eligible.length,96);
  assert.ok(cfg.eligible.every((s,i)=>s>=cfg.first&&(!i||s>cfg.eligible[i-1])));
  assert.deepEqual(cfg.seeds,[...cfg.consecutive,...cfg.eligible]);
  assert.equal(new Set([...unique,...cfg.seeds]).size,unique.length+cfg.seeds.length);
  assert.deepEqual(model.valid,ids(valid));
  assert.deepEqual(model.train,ids(train));
  const nets=loadNets();
  assert.deepEqual(model,freeze(nets,history(valid)),'测试前模型或阈值发生变化');
  for(const key of Object.keys(nets)){
    assert.deepEqual(model[key],nets[key]);
    checkHoldout(model[key],cfg.seeds,rule(key),goal);
  }
  checkHoldout(prev,cfg.seeds,base.rule,goal);
  const records=new Map();
  for(const s of cfg.seeds){
    const p=read('holdout/'+s);
    assert.equal(p.seed,s);
    for(const g of [p.baseline,p.alternative,p.stopped].filter(Boolean)){
      assert.equal(g.seed,s);
      assert.equal(g.modelStats.actionFailures,0);
      assert.deepEqual(g.modelStats.placementFallbacks,[]);
    }
    records.set(s,p);
  }
  return {model,records,cfg};
}
function test(){
  const {model,records,cfg}=testData();
  for(const group of ['consecutive','eligible'])report(group,cfg[group].map(s=>record(records.get(s))),model);
}
async function verify(historical){
  const records=new Map();
  let model;
  if(historical){
    model=read('selected');
    assert.deepEqual(model,freeze(loadNets(),history(valid)));
    for(const [group,seeds] of Object.entries({train:[61335,61249],eligible:[78101,78247,78561],recovery:[76162]})){
      for(const s of seeds){
        const p=read(old+group+'/'+s);
        if(stops.seeds.includes(s)){
          const q=read('stop/'+s);
          p.review=q.review;
          p.stopped=q.alternative;
        }
        records.set(s,p);
      }
    }
  }else{
    const data=testData();
    model=data.model;
    for(const [seed,p] of data.records){
      // Replay every opening at which the model can make a choice, even
      // when the early net turned down the alternative.
      if(p.decision)records.set(seed,p);
    }
  }
  const verified=[];
  if(records.size)await runBatch(new URL('silver-conditional.mjs',import.meta.url),[...records.keys()],8,p=>{
    const saved=records.get(p.seed);
    const a=collectDecision(model,saved.decision);
    const b=buildDecision(model,a.take?saved.review:null);
    assert.deepEqual(p.decision,saved.decision);
    assert.equal(p.score,a.score);
    if(a.take&&saved.review)assert.deepEqual(p.review,saved.review);
    if(!a.take)assert.equal(p.review,null);
    if(p.review)assert.equal(p.changed,b.take);
    const expected=!a.take?saved.baseline:b.take?saved.alternative:(saved.stopped??saved.alternative);
    for(const key of ['rounds','court','gains','win','hiddenCleared','total']){
      assert.deepEqual(p.alternative[key],expected[key],p.seed+' '+key);
    }
    verified.push({seed:p.seed,collect:a.take,build:b.take,hidden:expected.hiddenCleared,
      skill:expected.rounds.at(-1).bonds.灵巧??0});
    records.delete(p.seed);
  },{court:true,includeOffers:true,tempo:base.tempo,retain:true,reviewModel:model});
  assert.equal(records.size,0);
  save(historical?'historical-replay':'holdout-replay',verified.sort((a,b)=>a.seed-b.seed));
  console.log('引擎重跑一致',verified.length,'收牌',verified.filter(r=>r.collect).length,
    '继续',verified.filter(r=>r.build).length);
}

mkdirSync(root,{recursive:true});
const cmd=process.argv[2];
if(cmd==='prepare')prepare();
else if(cmd==='select')select();
else if(cmd==='test')test();
else if(cmd==='historical'||cmd==='verify')await verify(cmd==='historical');
else throw Error('用法 node tools/silver-review.mjs prepare|select|test|historical|verify');
