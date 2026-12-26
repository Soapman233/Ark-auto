import assert from 'node:assert/strict';
import {isMainThread} from 'node:worker_threads';
import {parseArgs} from 'node:util';
import {existsSync,readFileSync,writeFileSync,mkdirSync,renameSync,readdirSync} from 'node:fs';
import {resolve,join} from 'node:path';
import {config,goal as oldGoal,runBatch,playBatch} from '../lib/alpha-batch.mjs';
import {tempoDecision,acceptTempo,tempoFeatures} from '../lib/bond-tempo.mjs';
import {validateRanker,rankScore,checkHoldout} from '../lib/bond-ranker.mjs';
import {guardRule} from '../lib/bond-evaluation.mjs';
import {stackGoal as goal,stackProfile} from '../web/bond-levels.js';
import {version} from '../lib/study.mjs';
import {courtImpact} from '../lib/court-outcome.mjs';

const json=file=>JSON.parse(readFileSync(file,'utf8'));
function save(path,obj){
  writeFileSync(path+'.tmp',JSON.stringify(obj));
  renameSync(path+'.tmp',path);
}
function outcome(row,includeCourt=false) {
  const {peak,high,capped}=stackProfile(row.rounds.at(-1).bonds);
  const {win,hiddenCleared,total}=row;
  const score={win,hiddenCleared,total,peak,high,capped};
  if(includeCourt){
    const impact=courtImpact(row);
    score.courtRounds=impact.rounds;
    score.courtPeak=impact.peak;
  }
  return score;
}

async function playPair(seed,play,{tempo,model,rush,reference}) {
  const {courtStart,courtPick,fieldCourt,rushField,rushLayout}=await import(rush?'../lib/court-rush.mjs':'../lib/court-policy.mjs');
  const {arrangeCourt,inspectCourt}=await import('../lib/court-layout.mjs');
  const {reserveChoice}=await import('../lib/bond-reserve.mjs');
  async function episode(phase) {
    const court=[],reserve=[],actions={};
    const log=r=>actions[r]??={buys:[],kept:0,swaps:[]};
    let opening=null,decision=null,active=false,score=null;
    const trace=rush ? await (await import('../lib/court-trace.mjs')).startCourtTrace() : null;
    let row,gains;
    try { row=await play(phase,(m,ps,cands,logits,best)=>{
      const r=m.round;
      trace?.setRound(r);
      if(rush && ps.offers?.length && ['offer','skipOffer'].includes(cands[best].act.kind))
        return active && r<=13 ? courtPick(ps,cands,logits,best,log(r),r) : best;
      if(!opening && r<=8){
        opening=tempoDecision(r,ps,cands,logits,best);
        if(opening && acceptTempo(opening,rankScore(tempo,opening.x),tempo.selection.threshold,true))
          return opening.alternative;
      }
      if(r===15) return reserveChoice(ps,cands,logits,best,oldGoal.floor,reserve);
      if(!decision){
        decision=courtStart(r,ps,cands);
        if(decision){
          score=model ? rankScore(model,decision.x) : null;
          active=phase==='alternative' && (!model || score>model.selection.threshold);
        }
      }
      return active && r<=13 ? courtPick(ps,cands,logits,best,log(r),r) : best;
    },(when,m,ps)=>{
      trace?.setRound(m.round);
      if(when==='before'){
        if(active && m.round<=13) {
          if(rush)rushField(ps,log(m.round),m.round);
          else fieldCourt(ps,log(m.round));
        }
        return;
      }
      const moves=active && m.round<=13 ? (rush ? rushLayout(ps) : arrangeCourt(ps,true).moves) : [];
      court.push({...inspectCourt(ps),round:m.round,moves});
    }); } finally { gains=trace?.stop(); }
    assert.equal(court.length,row.rounds.length,'布阵检查不完整');
    return {row:{...row,court,...(gains?{gains}:{})},decision,active,score,actions};
  }
  if(reference){
    const baseline=json(join(reference,seed+'.json')).baseline;
    assert.equal(baseline.seed,seed);
    const b=await episode('alternative');
    const prior=b.active?b.decision.round-1:baseline.rounds.length;
    assert.deepEqual(baseline.rounds.slice(0,prior),b.row.rounds.slice(0,prior));
    return {seed,decision:b.decision,changed:b.active,reused:false,cachedBaseline:true,
      prediction:b.score,actions:b.actions,baseline,alternative:b.row};
  }
  const a=await episode('baseline');
  const reused=!a.decision || !!(model && a.score<=model.selection.threshold);
  const b=reused ? {...a,row:{...a.row,phase:'alternative'}} : await episode('alternative');
  assert.deepEqual(a.decision,b.decision);
  const before=a.decision?.round-1;
  if(!reused) assert.deepEqual(a.row.rounds.slice(0,before),b.row.rounds.slice(0,before));
  return {seed,decision:a.decision,changed:b.active,reused,prediction:b.score,
    actions:b.actions,baseline:a.row,alternative:b.row};
}

async function main() {
  const {values:v}=parseArgs({options:{base:{type:'string'},dir:{type:'string'},model:{type:'string'},
    rush:{type:'boolean'},reference:{type:'string'},
    seed:{type:'string'},count:{type:'string'},workers:{type:'string',default:'6'}}});
  const start=Number(v.seed),count=Number(v.count),workers=Number(v.workers);
  if(!v.dir || !v.base || !Number.isInteger(start) || start<1 || start>1e9 ||
    !Number.isInteger(count) || count<1 || count>1024 || !Number.isInteger(workers) || workers<1 || workers>8)
    throw Error('需要 --base 升本权重、--dir 结果目录、--seed 起始种子、--count 1–1024、--workers 1–8');
  const rush=!!v.rush;
  const {courtFeatures:features}=await import(rush?'../lib/court-rush.mjs':'../lib/court-policy.mjs');
  const seeds=Array.from({length:count},(_,i)=>start+i);
  const tempo=validateRanker(json(v.base),tempoFeatures);
  checkHoldout(tempo,seeds,'N20-level4-v1',oldGoal);
  assert.ok(tempo.selection?.mergeOnly && Number.isFinite(tempo.selection.threshold));
  const rule=(rush?'court-999-rush-v2-':'court-999-v1-')+guardRule(tempo).split('-').at(-1);
  const reference=v.reference && resolve(v.reference);
  if(reference){
    assert.ok(rush && !v.model);
    const source=json(join(reference,'config.json'));
    assert.deepEqual(source.tempo??source.parent,tempo);
    assert.deepEqual(source.config,config);
    assert.equal(source.version,version);
    assert.ok(seeds.every(s=>source.seeds.includes(s)));
    assert.ok([guardRule(tempo),'court-999-v1-'+guardRule(tempo).split('-').at(-1)].includes(source.rule));
  }
  const model=v.model ? validateRanker(json(v.model),features) : null;
  if(model) {
    checkHoldout(model,seeds,rule,goal);
    assert.ok(Number.isFinite(model.selection?.threshold),'需先固定阈值');
  }
  const dir=resolve(v.dir),file=k=>join(dir,k+'.json');
  const spec={rule,config,version,goal,seeds,features,tempo,model,...(reference?{reference:v.reference}:{})};
  mkdirSync(dir,{recursive:true});
  if(existsSync(file('config'))) assert.deepEqual(json(file('config')),spec,'续跑配置不一致');
  else { assert.equal(readdirSync(dir).length,0,'需要空目录'); save(file('config'),spec); }
  const pending=seeds.filter(s=>!existsSync(file(s))).filter(seed=>{
    if(!reference)return true;
    // Public opening exclusions in the pinned regulation pool. No future
    // combat information is used to skip unavailable branches.
    const baseline=json(join(reference,seed+'.json')).baseline;
    if(!baseline.bans.some(n=>['萨尔贡','奇迹'].includes(n)))return true;
    assert.equal(baseline.seed,seed);
    save(file(seed),{seed,decision:null,changed:false,reused:true,cachedBaseline:true,prediction:null,
      actions:{},baseline,alternative:{...baseline,phase:'alternative'}});
    return false;
  });
  if(pending.length) await runBatch(import.meta.url,pending,workers,p=>{
    save(file(p.seed),p);
    console.log(p.seed,p.decision?.round??'-',p.changed,outcome(p.baseline).peak,outcome(p.alternative).peak,
      p.alternative.court?.filter(c=>c.full).length);
  },{court:true,tempo,model,rush,reference,includeOffers:rush});
  const pairs=seeds.map(s=>json(file(s)));
  assert.deepEqual(pairs.map(p=>p.seed),seeds);
  const rows=pairs.filter(p=>p.changed).map(p=>({seed:p.seed,x:p.decision.x,
    baseline:outcome(p.baseline,rush),alternative:outcome(p.alternative,rush)}));
  if(!model) save(file('dataset'),{rule,features,seeds,goal,rows});
  const summary={openings:count,decisions:pairs.filter(p=>p.decision).length,
    changes:rows.length,simulations:(reference?0:count)+pairs.filter(p=>!p.reused).length};
  for(const k of ['baseline','alternative']){
    const games=pairs.map(p=>p[k]),wins=games.filter(g=>g.win),profiles=wins.map(g=>outcome(g));
    summary[k]={wins:wins.length,hidden:games.filter(g=>g.hiddenCleared).length,
      high:profiles.filter(p=>p.high).length,capped:profiles.filter(p=>p.capped).length,
      bestPeak:Math.max(0,...profiles.map(p=>p.peak)),full:games.filter(g=>g.court?.some(c=>c.full)).length};
  }
  save(file('summary'),summary);
  console.log(summary);
}
if(isMainThread) await main();
else await playBatch(playPair);
