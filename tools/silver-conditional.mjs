// Reuse frozen control runs. Only the public opening exclusions are used
// when skipping a branch. The model never sees the seed or the control row.
import assert from 'node:assert/strict';
import {isMainThread,workerData} from 'node:worker_threads';
import {mkdirSync,readFileSync,writeFileSync,existsSync,renameSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {runBatch,playBatch,config,goal as oldGoal} from '../lib/alpha-batch.mjs';
import {tempoDecision,acceptTempo,tempoFeatures} from '../lib/bond-tempo.mjs';
import {rankScore,validateRanker,checkHoldout} from '../lib/bond-ranker.mjs';
import {guardRule} from '../lib/bond-evaluation.mjs';
import {stackProfile,stackGoal as goal} from '../web/bond-levels.js';
import {version} from '../lib/study.mjs';
import {startPlan,delayPlan,resumePlan,releaseCourt} from '../lib/silver-policy.mjs';
import {openSix,delaySix,followSix,bossSix,supportPlan} from '../lib/silver-six.mjs';
import {reviewState} from '../lib/silver-review.mjs';
import {collectDecision,buildDecision} from '../lib/silver-decisions.mjs';

const root=fileURLToPath(new URL('../runs/bond-training/',import.meta.url));
const stages={train:['court-02/extra','court-02/guard','court-02/train','guard-01/confirm'],
  valid:['guard-01/paired','court-02/valid'],paired:['court-03/control'],recheck:['court-03/control'],
  recovery:['silver-test'],eligible:[]};
const read=f=>JSON.parse(readFileSync(f,'utf8'));
function save(f,data){
  writeFileSync(f+'.tmp',JSON.stringify(data));
  renameSync(f+'.tmp',f);
}
function outcome(g){
  const {peak,high,capped}=stackProfile(g.rounds.at(-1).bonds);
  const rounds=g.court?.filter(c=>c.full&&c.behind==='凛御银灰'&&g.gains?.[c.round]?.rear?.灵巧>0)??[];
  return {win:g.win,hiddenCleared:g.hiddenCleared,total:g.total,peak,high,capped,
    courtRounds:rounds.length,courtPeak:rounds.length?(g.rounds.at(-1).bonds.灵巧??0):0};
}
async function trial(seed,play,{tempo,model,retain,paired=false,control=false,reviewMode,reviewModel,bossPlan,fifth,seven}){
  if(paired){
    const base=await trial(seed,play,{tempo,model,retain,control:true});
    const baseline=base.alternative;
    if(!reviewMode)assert.ok(!baseline.bans.some(n=>['萨尔贡','奇迹','谢拉格'].includes(n)));
    if(reviewMode==='probe'&&!base.decision)return {...base,baseline,reused:true,review:null};
    const p=await trial(seed,play,{tempo,model,retain,reviewMode});
    assert.deepEqual(p.decision,base.decision);
    if(reviewMode==='probe'&&p.decision.round<=9){
      const needsStop=p.review?.eligible||Object.entries(p.actions).some(([r,t])=>r>=10&&t.mode&&t.mode!=='base');
      if(needsStop){
        const stop=await trial(seed,play,{tempo,model,retain,reviewMode:'stop'});
        assert.deepEqual(stop.decision,p.decision);
        assert.deepEqual(stop.review,p.review);
        for(const key of ['rounds','court'])assert.deepEqual(stop.alternative[key].slice(0,9),p.alternative[key].slice(0,9));
        for(let r=1;r<=9;r++){
          assert.deepEqual(stop.actions[r],p.actions[r]);
          assert.deepEqual(stop.alternative.gains[r],p.alternative.gains[r]);
        }
        p.stopped=stop.alternative;
      }
    }
    return {...p,baseline};
  }
  const {reserveChoice}=await import('../lib/bond-reserve.mjs');
  const {opportunity,pickStep,layoutStep,stage}=await import('../lib/silver-conditional.mjs');
  const {startCourtTrace}=await import('../lib/court-trace.mjs');
  const checks=fifth?await import('../lib/silver-checkpoints.mjs'):null;
  const points={},policy=typeof fifth==='object'?fifth:null;
  const six=policy?.format==='silver-six-v1';
  const snapshot=(bossPlan?.track||six)?(await import('../lib/silver-endgame.mjs')).supportState:null;
  const supportTools=(bossPlan?.keep||six)?await import('../lib/silver-support.mjs'):null;
  let support=bossPlan?.keep?supportTools:null;
  const pair=bossPlan?.pair?(await import('../lib/silver-boss-pair.mjs')).pairAtBoss:null;
  const sustain=seven?await import('../lib/silver-sustain.mjs'):null;
  const variety=seven?await import('../lib/bond-variety.mjs'):null;
  const chooseRoute=seven?.model?(await import('../lib/seven-route.mjs')).chooseRoute:null;
  const eight=seven?.eight?await (await import('../lib/eight-control.mjs')).controller8(seven.eight,points):null;
  const nine=seven?.nine?(await import('../lib/nine-control.mjs')).controller9(seven.nine,points):null;
  const ten=seven?.ten?(await import('../lib/ten-control.mjs')).controller10(seven.ten,points):null;
  const eleven=seven?.eleven?(await import('../lib/eleven-control.mjs')).controller11(seven.eleven,points):null;
  const special=seven?.brick?(await import('../lib/brick-trial.mjs')).controller(seven.brick,points):
    seven?.special?(await import('../lib/special-trial.mjs')).controller(seven.special,points):null;
  const trace=await startCourtTrace(),actions={},court=[];
  const log=r=>actions[r]??={buys:[],kept:0,swaps:[],picks:[],moves:[]};
  let row,gains,opening,decision=null,active=false,score=null,review=null;
  try{
    const priorPick=(m,ps,cands,logits,best)=>{
      const r=m.round;
      trace.setRound(r);
      if(!opening&&r<=8){
        opening=tempoDecision(r,ps,cands,logits,best);
        if(opening&&acceptTempo(opening,rankScore(tempo,opening.x),tempo.selection.threshold,true))return opening.alternative;
      }
      if(r===15)best=reserveChoice(ps,cands,logits,best,oldGoal.floor,[]);
      if(snapshot&&active&&r===14&&!points.endgame){
        points.endgame=snapshot(ps,review,court,log(13));
        if(six){
          points.end=bossSix(policy,points.endgame);
          if(points.end.route==='position'){
            points.release=true;
            active=false;
          }else if(points.end.route==='support'){
            bossPlan=supportPlan;
            support=supportTools;
          }
        }
      }
      if(bossPlan?.track&&r===15)log(r).mode='base';
      if(support&&r>=14)best=support.keepPick(ps,cands,logits,best,bossPlan);
      if(!decision){
        decision=opportunity(r,ps,cands);
        if(decision){
          if(policy){
            const start=six?openSix(policy,decision):startPlan(policy,decision);
            points.start=start;
            score=start.score;
            active=seven?.forceBuild||start.take;
          }else if(reviewModel){
            const start=collectDecision(reviewModel,decision);
            score=start.score;
            active=start.take;
          }else{
            score=model?rankScore(model,decision.x):null;
            active=!control&&(!model||score>model.selection.threshold);
          }
        }
      }
      if((reviewMode||reviewModel||policy)&&active&&r===10&&!review){
        review=reviewState(ps,decision,log(9));
        review.eligible=stage(r,ps)==='build';
        if(reviewMode==='stop')active=false;
        if(reviewModel)active=buildDecision(reviewModel,review).take;
        if(policy){
          points.resume=six?followSix(policy,review):resumePlan(policy,review);
          active=seven?.forceBuild?review.eligible:points.resume.take;
        }
      }
      if(bossPlan&&active&&r===14)log(r).mode=bossPlan.base?'base':'finish';
      if(!six&&fifth&&active&&r===14&&!points.boss){
        points.boss=checks.bossCheckpoint(ps,court);
        if(points.boss&&(fifth==='finish'||(policy&&releaseCourt(points.boss)))){
          points.release=true;
          active=false;
        }
      }
      if(seven&&!points.route&&r>=11&&r<=13){
        const state=active?sustain.sustainState(r,ps,actions):
          r===13&&m.arkLastRound?.round===12?variety.varietyState(m,ps):null;
        if(state){
          const kind=active?'court':'variety';
          const choice=chooseRoute?chooseRoute(seven.model,kind,state):
            {plan:seven.kind===kind?seven.plan:null};
          points.route={kind,state,...choice};
        }
      }
      if(eight?.observe(r,m,ps,active,actions)){
        points.earlyExit??=r;
        active=false;
      }
      nine?.observe(r,m,ps,active);
      if(seven?.exit&&active&&r===13&&points.route?.kind==='court'){
        active=false;
        points.earlyExit=r;
        if(seven.exit==='cover'){
          bossPlan=supportPlan;
          support=supportTools;
        }
      }
      if(!active){
        const route=points.route;
        const choice=route?.kind==='variety'&&route.plan?
          variety.varietyPick(route.state,route.plan,r,ps,cands,logits,best,log(r)):best;
        const prior=eight?eight.sidePick(r,ps,cands,logits,choice,log(r)):choice;
        if(eleven)return eleven.pick(r,m,ps,cands,logits,prior,log(r));
        if(ten)return ten.pick(r,m,ps,cands,logits,prior,log(r));
        return nine?nine.pick(r,ps,cands,logits,prior,log(r)):prior;
      }
      if(points.route?.kind==='court'){
        const plan=eight?eight.courtPlan(points.route.plan):points.route.plan;
        const i=plan?sustain.sustainPick(plan,r,ps,cands,logits,best,log(r),actions):null;
        if(i!=null)return eight?eight.elitePick(r,ps,cands,logits,best,i,log(r)):i;
      }
      const picked=pickStep(r,ps,cands,logits,best,log(r));
      if(fifth&&r<=9&&log(r).level?.redirected&&!points.level){
        points.level=checks.levelCheckpoint(r,ps,cands,logits,best,picked,log(r-1),decision);
        if(policy&&points.level)points.pause=six?delaySix(policy.parent,points.level):delayPlan(policy,points.level);
        if(!seven?.forceBuild&&points.level&&(fifth==='delay'||points.pause?.take)){
          points.delay=true;
          active=false;
          log(r).mode='base';
          delete log(r).level;
          return best;
        }
      }
      return eight?eight.elitePick(r,ps,cands,logits,best,picked,log(r)):picked;
    };
    const pick=special?(m,ps,cands,logits,best)=>special.pick(m.round,m,ps,cands,logits,
      priorPick(m,ps,cands,logits,best),log(m.round)):priorPick;
    row=await play(control?'baseline':'alternative',pick,(when,m,ps)=>{
      trace.setRound(m.round);
      const rec=log(m.round);
      if(support&&m.round>=14)support.supportStep(when,m.round,ps,rec,bossPlan);
      if(points.release&&when==='after')checks.positionPepe(m.round,ps,rec);
      if(pair&&m.round===14&&when==='after')pair(ps,rec,bossPlan);
      if(pair&&bossPlan.final&&m.round===15&&when==='after')pair(ps,rec,{pair:bossPlan.final,solo:true});
      const route=points.route;
      if(route?.kind==='variety'&&route.plan)
        variety.varietyLayout(route.state,route.plan,when,m.round,ps,rec);
      eight?.sideLayout(when,m.round,ps,rec);
      if(!active)eleven?.layout(when,m.round,m,ps,rec);
      if(!active)ten?.layout(when,m.round,m,ps,rec);
      if(!active)nine?.layout(when,m.round,ps,rec);
      layoutStep(when,m.round,ps,rec,retain&&!!court[8]?.full,m.round===14?bossPlan:null);
      if(route?.kind==='court'){
        const plan=eight?eight.courtPlan(route.plan):route.plan;
        if(plan)sustain.sustainLayout(plan,when,m.round,ps,rec,actions);
      }
      special?.layout(when,m.round,m,ps,rec);
      if(when==='after'){
        court.push({...rec.court,round:m.round});
        rec.field=[...ps.board].filter(([,p])=>p.kind==='chess')
          .map(([key,p])=>[ps.gd.chess(p.id).name,key,p.dir||'RIGHT']);
      }
    });
  }finally{gains=trace.stop();}
  assert.equal(row.rounds.length,court.length);
  return {seed,decision,changed:active,score,reused:false,actions,alternative:{...row,court,gains},
    ...(fifth?{points}:{}),
    ...(reviewMode||reviewModel||policy?{review}:{})};
}

async function main(){
  const [stage,num='6',...extra]=process.argv.slice(2),workers=Number(num);
  const retain=extra[0]==='--retain';
  if(retain)extra.shift();
  assert.ok(Object.hasOwn(stages,stage)&&Number.isInteger(workers)&&workers>=1&&workers<=8&&!extra.length,
    '用法 node tools/silver-conditional.mjs train|valid|paired|recheck|recovery|eligible [workers] [--retain]');
  const {features}=await import('../lib/silver-conditional.mjs');
  const tempo=validateRanker(read(join(root,'tempo-01/confirm/candidate.json')),tempoFeatures);
  const hash=guardRule(tempo).split('-').at(-1),baseRule='silver-conditional-v3-'+hash;
  const rule=retain?'silver-conditional-v3-retain-'+hash:baseRule;
  const home=join(root,'court-03',retain?'retain':'');
  const dir=join(home,stage),file=id=>join(dir,id+'.json');
  const model=stage==='recheck'?validateRanker(read(join(home,'selected.json')),features):null;
  const inputs=new Map();
  for(const source of stages[stage]){
    const cfg=read(join(root,source,'config.json'));
    assert.deepEqual(cfg.tempo??cfg.parent,tempo);
    const historical=source==='silver-test';
    if(historical){
      assert.equal(cfg.trial.id,'mix-damage-2');
      assert.deepEqual(cfg.seeds,Array.from({length:64},(_,i)=>76101+i));
    }else{
      assert.deepEqual(cfg.config,config);
      assert.equal(cfg.version,version);
      assert.ok([guardRule(tempo),'court-999-rush-v2-'+hash].includes(cfg.rule));
    }
    for(const seed of cfg.seeds){
      assert.ok(!inputs.has(seed));
      const entry=read(join(root,source,seed+'.json')).baseline;
      const g=historical?{...entry.row,gains:entry.gains,
        court:entry.row.rounds.map(({round})=>({...entry.logs[round].court,round}))}:entry;
      assert.equal(g.seed,seed);
      assert.equal(g.modelStats.modeId,'mode_single_20');
      assert.equal(g.modelStats.version,'0.3.1');
      assert.equal(g.modelStats.placement,'0.2.0');
      assert.equal(g.modelStats.actionFailures,0);
      assert.deepEqual(g.modelStats.placementFallbacks,[]);
      if(!g.court)assert.ok(g.rounds.every(r=>!['佩佩','阿米娅','Mon3tr','凛御银灰'].every(n=>r.before.units.some(u=>u.endsWith(n)))));
      inputs.set(seed,g);
    }
  }
  const paired=stage==='eligible';
  const seeds=paired?await (await import('../lib/silver-openings.mjs')).eligibleOpenings(78101,64):[...inputs.keys()];
  checkHoldout(tempo,seeds,'N20-level4-v1',oldGoal);
  if(paired)checkHoldout(validateRanker(read(join(home,'selected.json')),features),seeds,rule,goal);
  if(model)checkHoldout(model,seeds,rule,goal);
  const spec={rule,config,version,goal,seeds,features,tempo,model,sources:stages[stage]};
  mkdirSync(dir,{recursive:true});
  if(existsSync(file('config')))assert.deepEqual(read(file('config')),spec);
  else save(file('config'),spec);
  const pending=[];
  if(paired)pending.push(...seeds.filter(s=>!existsSync(file(s))));
  const original=join(root,'court-03',stage);
  const canReuse=retain&&['train','valid'].includes(stage)&&existsSync(join(original,'summary.json'));
  if(canReuse)assert.deepEqual(read(join(original,'config.json')),{...spec,rule:baseRule});
  for(const [seed,baseline] of inputs){
    if(existsSync(file(seed)))continue;
    if(baseline.bans.some(n=>['萨尔贡','奇迹','谢拉格'].includes(n))){
      save(file(seed),{seed,decision:null,changed:false,reused:true,baseline,
        alternative:{...baseline,phase:'alternative'}});
    }else{
      // The two policies are identical until the end of round 9. The
      // retained policy can diverge only if a court was already facing Pepe.
      if(canReuse){
        const p=read(join(original,seed+'.json'));
        assert.equal(p.seed,seed);
        assert.deepEqual(p.baseline,baseline);
        if(!p.alternative.court[8]?.full){
          save(file(seed),{...p,cached:true});
          continue;
        }
      }
      pending.push(seed);
    }
  }
  if(pending.length)await runBatch(import.meta.url,pending,workers,p=>{
    const baseline=paired?p.baseline:inputs.get(p.seed);
    const stop=p.changed?p.decision.round-1:baseline.rounds.length;
    assert.deepEqual(p.alternative.rounds.slice(0,stop),baseline.rounds.slice(0,stop));
    if(!p.changed)assert.deepEqual(p.alternative.rounds,baseline.rounds);
    save(file(p.seed),{...p,baseline});
  },{court:true,includeOffers:true,tempo,model,retain,paired});
  const pairs=seeds.map(s=>read(file(s)));
  assert.deepEqual(pairs.map(p=>p.seed),seeds);
  const rows=pairs.filter(p=>p.changed).map(p=>({seed:p.seed,x:p.decision.x,
    baseline:outcome(p.baseline),alternative:outcome(p.alternative)}));
  if(stage==='train')save(file('dataset'),{rule,features,seeds,goal,rows});
  const summary={openings:seeds.length,simulations:pairs.filter(p=>!p.reused&&!p.cached).length*(paired?2:1),
    cached:pairs.filter(p=>p.cached).length,
    decisions:pairs.filter(p=>p.decision).length,chosen:rows.length};
  for(const key of ['baseline','alternative']){
    const games=pairs.map(p=>p[key]),wins=games.filter(g=>g.win).map(outcome);
    summary[key]={wins:wins.length,hidden:wins.filter(g=>g.hiddenCleared).length,
      high:wins.filter(g=>g.high).length,formed:games.filter(g=>g.court?.some(c=>c.full&&c.behind==='凛御银灰')).length,
      effective:games.filter(g=>outcome(g).courtRounds).length,highCourt:wins.filter(g=>g.courtPeak>goal.highAbove).length,
      capped:wins.filter(g=>g.courtPeak===goal.cap).length,best:Math.max(0,...wins.map(g=>g.courtPeak))};
  }
  save(file('summary'),summary);
  console.log(summary);
}
if(isMainThread)await main();
else await playBatch(async(seed,play,options)=>{
  if(options.brick){
    const {pairedTrial}=await import('../lib/brick-trial.mjs');
    return pairedTrial(seed,play,options,trial);
  }
  if(options.special){
    const {pairedTrial}=await import('../lib/special-trial.mjs');
    return pairedTrial(seed,play,options,trial);
  }
  if(options.eleven){
    const job=seed,results={};
    const compare=options.eleven.compare;
    const choose=compare?(await import('../lib/eleven-control.mjs')).choose:null;
    for(const plan of job.plans){
      if(compare&&plan!=='base'&&!compare.some(m=>choose(m,results.base.points.eleven)===plan))continue;
      if(plan==='base'&&results.model&&!Object.values(results.model.points.eleven).some(e=>e.plan))continue;
      if(results.base&&plan!=='model'&&!results.base.points.eleven[plan])continue;
      const eleven={force:plan,model:plan==='model'?options.eleven.model:null};
      const seven={model:options.seven.model,eight:{model:options.eight.model},eleven};
      results[plan]=await trial(job.seed,play,{...options,seven});
    }
    if(compare){
      const {originalGame}=await import('../lib/webtrain-reference.mjs');
      return {seed:job.seed,results,original:await originalGame(play)};
    }
    return {seed:job.seed,results};
  }
  if(options.ten){
    const {firstChoice}=await import('../lib/ten-choice.mjs');
    const job=seed,results={};
    for(const plan of job.plans){
      const events=results.base?.points.ten;
      if(events&&!(plan==='model'?firstChoice(options.ten.model,events):events[plan]))continue;
      const ten={force:plan,sargon:!!job.sargon,extended:!!job.extended,model:plan==='model'?options.ten.model:null};
      const seven={model:options.seven.model,eight:{model:options.eight.model},ten};
      results[plan]=await trial(job.seed,play,{...options,seven});
    }
    return {seed:job.seed,results};
  }
  if(options.nine){
    const {decide}=await import('../lib/nine-control.mjs');
    const job=seed,results={};
    for(const plan of job.plans){
      const events=results.base?.points.nine;
      if(events&&plan!=='model'&&!events[job.only])continue;
      if(events&&plan==='model'&&!Object.entries(events).some(([k,e])=>decide(options.nine.model,k,e.state).plan))continue;
      const nine={force:plan,only:job.only,model:plan==='model'?options.nine.model:null};
      const seven={model:options.seven.model,eight:{model:options.eight.model},nine};
      results[plan]=await trial(job.seed,play,{...options,seven});
    }
    return {seed:job.seed,results};
  }
  if(options.eight){
    const {choose8,kindOf}=await import('../lib/eight-choice.mjs');
    const job=seed,results={};
    for(const plan of job.plans){
      if(plan!=='base'){
        const observed=results.base?.points.eight;
        if(observed&&plan!=='model'&&!observed[kindOf(plan)])continue;
        if(observed&&plan==='model'&&!Object.entries(observed).some(([k,e])=>
          choose8(options.eight.model,k,e.state).plan))continue;
      }
      const eight={force:plan,model:plan==='model'?options.eight.model:null,courtOnly:job.courtOnly};
      const seven={forceBuild:job.forceBuild,model:options.seven.model,eight};
      results[plan]=await trial(job.seed,play,{...options,seven});
    }
    return {seed:job.seed,results};
  }
  if(options.seven){
    const job=seed,results={};
    for(const plan of job.plans){
      const exit=job.diagnose&&['exit','cover'].includes(plan)?plan:null;
      const seven={forceBuild:job.forceBuild,kind:job.kind,exit,plan:plan==='base'||exit?null:plan,
        model:plan==='model'?options.seven.model:null};
      results[plan]=await trial(job.seed,play,{...options,seven});
      if(plan==='base'&&job.skip){
        const route=results.base.points.route;
        if(!route)break;
        if(job.skipUnchanged){
          const {chooseRoute}=await import('../lib/seven-route.mjs');
          if(!chooseRoute(options.seven.model,route.kind,route.state).plan)break;
        }
      }
    }
    return {seed:job.seed,results};
  }
  if(!options.probes)return trial(seed,play,options);
  const bossPlan=options.probes[workerData.workerIndex];
  return {...await trial(seed,play,{...options,bossPlan}),bossPlan};
});
