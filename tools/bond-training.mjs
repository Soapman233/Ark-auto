import assert from 'node:assert/strict';
import { isMainThread } from 'node:worker_threads';
import { mkdirSync, writeFileSync, renameSync, readFileSync, existsSync, readdirSync } from 'node:fs';
import { resolve,join } from 'node:path';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { guardRule } from '../lib/bond-evaluation.mjs';
import { config, goal, runBatch, playBatch } from '../lib/alpha-batch.mjs';
import { kindCount, goalStats } from '../lib/bond-goal.mjs';
import { acceptTempo, tempoDecision, tempoFeatures } from '../lib/bond-tempo.mjs';
import { version } from '../lib/study.mjs';

const tempoRule='N20-level4-v1';
const json=path=>JSON.parse(readFileSync(path,'utf8'));
function write(path,value){
  writeFileSync(path+'.tmp',JSON.stringify(value));
  renameSync(path+'.tmp',path);
}

async function playPair(seed,play,{model,threshold,parent}) {
  const {reserveChoice}=await import('../lib/bond-reserve.mjs');
  const {rankScore}=await import('../lib/bond-ranker.mjs');
  const guard=parent ? (await import('../lib/bond-guard.mjs')).guardDecision : null;
  const scope=model?.selection?.scope;
  async function episode(phase) {
    const events=[],guards=[];
    let opening=null;
    let decision=null,changed=false,prediction=null;
    const row=await play(phase,(m,ps,actions,logits,best)=>{
      if (m.round===15) best=reserveChoice(ps,actions,logits,best,goal.floor,events);
      if (guard) {
        if (!opening && m.round<=8) {
          opening=tempoDecision(m.round,ps,actions,logits,best);
          if (opening && acceptTempo(opening,rankScore(parent,opening.x),parent.selection.threshold,true))
            return opening.alternative;
        }
        if (decision && (!changed || decision.round!==m.round)) return best;
        const d=guard(m.round,ps,actions,logits,best,goal.floor,decision?.lost.map(b=>b.id),scope);
        if (!d) return best;
        if (!decision) {
          decision=d;
          if(model) prediction=rankScore(model,d.x);
          changed=phase!=='baseline' && (!model || prediction>threshold);
        }
        if(!changed) return best;
        guards.push(d);
        return d.alternative;
      }
      if (decision) return best;
      decision=tempoDecision(m.round,ps,actions,logits,best);
      if (!decision || phase==='baseline') return best;
      if (model) prediction=rankScore(model,decision.x);
      changed=!model || acceptTempo(decision,prediction,threshold,model.selection?.mergeOnly);
      return changed ? decision.alternative : best;
    });
    return {row,events,decision,changed,prediction,guards};
  }
  const a=await episode('baseline');
  // With no eligible branch both deterministic policies are identical.
  const reused=!!guard && (!a.decision || (model && a.prediction<=threshold));
  const b=reused ? {...a,row:{...a.row,phase:'alternative'}} : await episode('alternative');
  assert.deepEqual(a.decision,b.decision,'两次模拟的决策点不一致');
  const prior=b.changed ? b.decision.round-1 : a.row.rounds.length;
  assert.deepEqual(a.row.rounds.slice(0,prior),b.row.rounds.slice(0,prior),'分支前对局不一致');
  if(!b.changed) assert.deepEqual(a.row.rounds,b.row.rounds);
  return {seed,decision:a.decision,changed:b.changed,prediction:b.prediction,
    ...(parent ? {reused:!!reused,guardEvents:b.guards} : {}),
    baseline:a.row,alternative:b.row,reserveEvents:[a.events,b.events]};
}

const outcome=r=>({win:r.win,hiddenCleared:r.hiddenCleared,total:r.total,kinds:kindCount(r,goal.floor)});
function pairedTable(dir,pairs,features){
  const substituteIndex=features.indexOf('substitutes'), guard=substituteIndex!==-1;
  const joint=r=>Number(r.win && r.total>=goal.total && r.kinds>=goal.kinds);
  const results=r=>[+r.win,+r.hiddenCleared,r.total,r.kinds,joint(r)];
  const header=['种子','回合','原动作','对比动作','对比干员',
    ...(guard?['来源','可能失效的盟约','替补数','实际改选次数']:['买入可合成']),'预测收益差','改选',
    ...['基线','实验'].flatMap(name=>['主线','隐藏','总层','达标种数','联合达标'].map(k=>name+k))];
  const counts={gained:0,lost:0,retained:0,neither:0};
  const rows=pairs.map(p=>{
    const a=outcome(p.baseline),b=outcome(p.alternative),d=p.decision;
    counts[joint(a)?(joint(b)?'retained':'lost'):(joint(b)?'gained':'neither')]++;
    const context=guard ? [d?.area,d?.lost.map(b=>b.name+b.layers).join('、'),d?.x[substituteIndex],p.guardEvents.length] : [+!!d?.merge];
    return [p.seed,d?.round,d?.original,d?.replacement,d?.card,...context,p.prediction,+p.changed,
      ...results(a),...results(b)];
  });
  const escape=v=>typeof v==='string' ? '"'+v.replaceAll('"','""')+'"' : v;
  const csv=[header,...rows].map(row=>row.map(escape).join(',')).join('\r\n');
  writeFileSync(join(dir,'pairs.csv'),'\uFEFF'+csv+'\r\n');
  return counts;
}
async function main(){
  const {values:v}=parseArgs({options:{
    seed:{type:'string'},count:{type:'string',default:'16'},workers:{type:'string',default:'6'},
    dir:{type:'string'},model:{type:'string'},threshold:{type:'string'},
    'merge-only-after':{type:'string'},'guard-base':{type:'string'},'hand-only-after':{type:'string'}
  }});
  const model=v.model ? json(v.model) : null;
  const seed=Number(v.seed), count=Number(v.count), workers=Number(v.workers);
  const threshold=Number(v.threshold ?? model?.selection?.threshold ?? 0);
  if (!Number.isInteger(seed)||seed<17001||seed>1e9||!Number.isInteger(count)||count<1||count>1024||
      !Number.isInteger(workers)||workers<1||workers>8||!Number.isFinite(threshold)) {
    throw Error('请指定 --seed 17001..10亿，--count 1..1024，--workers 1..8');
  }
  const seeds=Array.from({length:count},(_,i)=>seed+i);
  const parent=v['guard-base'] ? json(v['guard-base']) : null;
  let rule=tempoRule,features=tempoFeatures;
  if(parent) {
    const {validateRanker,checkHoldout}=await import('../lib/bond-ranker.mjs');
    validateRanker(parent,tempoFeatures);
    checkHoldout(parent,seeds,tempoRule,goal);
    assert.ok(parent.selection?.mergeOnly && Number.isFinite(parent.selection.threshold),'请选择只在合成时改选的基线模型');
    assert.ok(!v['merge-only-after'],'转阵实验不可再次调整升本策略');
    rule=guardRule(parent);
    features=(await import('../lib/bond-guard.mjs')).guardFeatures;
  }
  if (v['merge-only-after']) {
    // Restrict a frozen policy after inspecting another evaluation. Its seeds
    // now count as development data and cannot be used to confirm this rule.
    const prior=json(join(v['merge-only-after'],'config.json'));
    assert.ok(model?.selection && !model.selection.mergeOnly,'请使用已选阈值的原模型');
    assert.deepEqual(prior.model,model,'前次评估使用了不同的模型');
    assert.equal(prior.threshold,threshold);
    model.selection.mergeOnly=true;
    model.selection.exploratorySeeds=prior.seeds;
  }
  if (v['hand-only-after']) {
    const prior=json(join(v['hand-only-after'],'evaluation.json'));
    assert.ok(parent && model?.selection && !model.selection.scope,'请选择已评估的转阵模型');
    assert.deepEqual(prior.model,model,'前次评估使用了不同的模型');
    assert.equal(prior.rule,rule,'前次评估基线不一致');
    model.selection.scope='hand';
    model.selection.exploratorySeeds=prior.seeds;
  }
  if (!model && threshold!==0) throw Error('--threshold 需要同时指定 --model');
  if (model) {
    const {validateRanker,checkHoldout}=await import('../lib/bond-ranker.mjs');
    validateRanker(model,features);
    if (model.selection?.scope!==undefined) {
      assert.ok(parent && model.selection.scope==='hand' && model.selection.exploratorySeeds?.length,
        '限定转阵范围的模型须包含已用的测试种子');
    }
    checkHoldout(model,seeds,rule,goal);
    if(model.selection) assert.equal(threshold,model.selection.threshold,'此模型选型后阈值已固定');
  }
  const dir=resolve(v.dir??fileURLToPath(new URL('../runs/bond-training/'+Date.now(),import.meta.url)));
  const specification={rule,version,config,goal,seeds,features,model,threshold,...(parent ? {parent} : {})};
  mkdirSync(dir,{recursive:true});
  const params=join(dir,'config.json');
  if (existsSync(params)) assert.deepEqual(json(params),specification,'已有目录参数不匹配');
  else {
    assert.equal(readdirSync(dir).length,0,'请选择空目录或同一实验的续跑目录');
    write(params,specification);
  }
  const path=s=>join(dir,s+'.json');
  const remaining=seeds.filter(s=>!existsSync(path(s)));
  console.log(dir,'剩余',remaining.length);
  if (remaining.length) await runBatch(import.meta.url,remaining,workers,p=>{
    write(path(p.seed),p);
    console.log(p.seed,p.decision?.round??'-',p.decision?.original??'-',p.changed?p.decision.replacement:'原方案',
      p.baseline.total,p.alternative.total,+p.baseline.hiddenCleared,+p.alternative.hiddenCleared);
  },{model,threshold,parent});
  const pairs=seeds.map(seed=>{
    const row=json(path(seed));
    assert.equal(row.seed,seed);
    return row;
  });
  const summary={games:count,decisions:pairs.filter(p=>p.decision).length,changes:pairs.filter(p=>p.changed).length,
    ...(parent ? {simulations:count+pairs.filter(p=>!p.reused).length} : {}),
    baseline:goalStats(pairs.map(p=>p.baseline),goal),alternative:goalStats(pairs.map(p=>p.alternative),goal),
    pairedJoint:pairedTable(dir,pairs,features)};
  if (!model) {
    const rows=pairs.filter(p=>p.changed).map(p=>({seed:p.seed,x:p.decision.x,
      baseline:outcome(p.baseline),alternative:outcome(p.alternative)}));
    write(join(dir,'dataset.json'),{rule,features,seeds,rows});
  } else if (v['merge-only-after'] || v['hand-only-after']) {
    write(join(dir,'candidate.json'),model);
  }
  write(join(dir,'summary.json'),summary);
  console.log(summary);
}
if (isMainThread) await main();
else await playBatch(playPair);
