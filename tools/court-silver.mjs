// Matched diagnostic on a training opening. Never used to select the model.
import assert from 'node:assert/strict';
import {isMainThread,workerData} from 'node:worker_threads';
import {mkdirSync,readFileSync,writeFileSync,existsSync} from 'node:fs';
import {runBatch,playBatch,goal} from '../lib/alpha-batch.mjs';
import {tempoDecision,acceptTempo} from '../lib/bond-tempo.mjs';
import {rankScore,checkHoldout} from '../lib/bond-ranker.mjs';
import {stackProfile} from '../web/bond-levels.js';
import {silver,ops,chess,name,move,loc,choose,field,align,aimPallas,finalPick} from '../lib/silver-line.mjs';

const path=k=>new URL('../runs/bond-training/'+k,import.meta.url);
const read=f=>JSON.parse(readFileSync(f,'utf8'));
async function playPlan(seed,play,{tempo,plans,trial,control=false}){
  const {courtStart,courtPick,rushField,rushLayout}=await import('../lib/court-rush.mjs');
  const {startCourtTrace}=await import('../lib/court-trace.mjs');
  const {inspectCourt}=await import('../lib/court-layout.mjs');
  const {reserveChoice}=await import('../lib/bond-reserve.mjs');
  const plan=trial??plans[workerData.workerIndex].shift();
  const trace=await startCourtTrace(),logs={};
  const log=r=>logs[r]??={buys:[],swaps:[],kept:0,moves:[],picks:[]};
  let opening,decision,row,gains;
  try{
    row=await play(control?'baseline':plan.id,(m,ps,cands,logits,best)=>{
      const r=m.round;
      trace.setRound(r);
      if(!opening && r<=8 && !ps.offers?.length){
        opening=tempoDecision(r,ps,cands,logits,best);
        if(opening&&acceptTempo(opening,rankScore(tempo,opening.x),tempo.selection.threshold,true))return opening.alternative;
      }
      if(r===15)best=reserveChoice(ps,cands,logits,best,goal.floor,[]);
      decision??=courtStart(r,ps,cands);
      if(!decision || control || (trial && !decision.silver))return best;
      if(r===15&&plan.finish)return finalPick(ps,cands,logits,best,plan,log(r));
      if(r>=plan.start && r<=plan.last)return choose(ps,cands,logits,best,plan,log(r));
      return r<plan.start?courtPick(ps,cands,logits,best,log(r),r):best;
    },(when,m,ps)=>{
      const r=m.round,rec=log(r);
      trace.setRound(r);
      if(control || (trial && !decision?.silver)){
        rec.court=inspectCourt(ps);
        return;
      }
      if(when==='before'){
        if(r===15&&plan.finish==='field'){
          const p=ps.hand.find(q=>chess(q)&&name(ps,q)==='隐德来希');
          const q=ops(ps).find(t=>name(ps,t)===plan.replace);
          if(p&&q&&ps._legal(p,...loc(ps,q).split(',').map(Number)))move(ps,p,loc(ps,q),q.dir||'RIGHT',rec.moves);
        }else if(decision&&r<plan.start)rushField(ps,rec,r);
        else if(r>=plan.start&&r<=plan.last)field(ps,{...plan,stacks:r===15&&plan.finish==='damage'?false:plan.stacks,cloud:r>=plan.cloudFrom},rec.moves);
        return;
      }
      if(decision&&r<plan.start)rec.moves=rushLayout(ps);
      else if(r>=plan.start&&r<=plan.last&&!align(ps,rec.moves,plan.right,r>=14?((r===15&&plan.final)||plan.focus):null))rec.moves.push(...rushLayout(ps));
      if(r>=plan.aimFrom && r<=(plan.aimTo??15))aimPallas(ps,rec.moves);
      rec.court=inspectCourt(ps);
      rec.field=[...ps.board].filter(([,p])=>chess(p)).map(([k,p])=>[name(ps,p),k,p.dir||'RIGHT']);
      rec.hand=ps.hand.filter(chess).map(p=>name(ps,p));
    });
  }finally{gains=trace.stop();}
  if(!trial){
    const ref=read(path('court-02/extra/'+seed+'.json')).alternative;
    assert.deepEqual(row.rounds.slice(0,plan.start-1),ref.rounds.slice(0,plan.start-1));
  }
  const formed=Object.keys(logs).filter(r=>logs[r].court.full&&logs[r].court.behind===silver);
  const last=row.rounds.at(-1);
  const summary={id:plan.id,win:row.win,hidden:row.hiddenCleared,hp:last.hp,formed,
    rear:formed.reduce((n,r)=>n+(gains[r].rear.灵巧??0),0),skill:last.bonds.灵巧??0,peak:Math.max(0,...Object.values(last.bonds))};
  if(trial)return {seed,decision:decision??null,logs,row,gains,summary:{...summary,id:row.phase}};
  return {seed,plan,logs,row,gains,summary};
}
async function compare(seed,play,options){
  const baseline=await playPlan(seed,play,{...options,control:true});
  if(!baseline.decision?.silver)return {seed,baseline};
  const alternative=await playPlan(seed,play,options);
  assert.deepEqual(alternative.decision,baseline.decision);
  const stop=baseline.decision.round-1;
  assert.deepEqual(alternative.row.rounds.slice(0,stop),baseline.row.rounds.slice(0,stop));
  return {seed,baseline,alternative};
}
async function holdout(){
  const dir=path('silver-test/'),file=k=>new URL(k+'.json',dir);
  const tempo=read(path('court-02/extra/config.json')).tempo;
  const trial=read(path('court-silver/mix-damage-2.json')).plan;
  const seeds=Array.from({length:64},(_,i)=>76101+i);
  checkHoldout(tempo,seeds,'N20-level4-v1',goal);
  const spec={seeds,trial,tempo};
  mkdirSync(dir,{recursive:true});
  if(existsSync(file('config')))assert.deepEqual(read(file('config')),spec);
  else writeFileSync(file('config'),JSON.stringify(spec));
  const pending=seeds.filter(s=>!existsSync(file(s)));
  if(pending.length)await runBatch(import.meta.url,pending,8,pair=>{
    writeFileSync(file(pair.seed),JSON.stringify(pair));
  },{court:true,includeOffers:true,tempo,trial});
  const pairs=seeds.map(s=>read(file(s)));
  assert.deepEqual(pairs.map(p=>p.seed),seeds);
  const eligible=pairs.filter(p=>p.alternative).length;
  const summary={openings:seeds.length,eligible,simulations:seeds.length+eligible};
  for(const key of ['baseline','alternative']){
    const all=pairs.map(p=>p[key]??p.baseline),wins=all.filter(t=>t.row.win);
    const levels=wins.map(t=>stackProfile(t.row.rounds.at(-1).bonds));
    summary[key]={wins:wins.length,hidden:wins.filter(t=>t.row.hiddenCleared).length,
      high:levels.filter(l=>l.high).length,capped:levels.filter(l=>l.capped).length,
      silver:all.filter(t=>t.summary.formed.length).length,effective:all.filter(t=>t.summary.rear>0).length,
      skillHigh:wins.filter(t=>t.summary.skill>500).length,bestSkill:Math.max(0,...wins.map(t=>t.summary.skill))};
  }
  writeFileSync(file('summary'),JSON.stringify(summary,null,2));
  const result=t=>[+t.row.win,+t.row.hiddenCleared,t.summary.skill,stackProfile(t.row.rounds.at(-1).bonds).peak];
  const header=['种子','转四合院','基线主线','基线隐藏','基线灵巧','基线单项最高','实验主线','实验隐藏','实验灵巧','实验单项最高',
    '银灰在身后回合数','成型时身后灵巧加层','实验生命'];
  const csv=pairs.map(({seed,baseline,alternative})=>{
    const chosen=alternative??baseline;
    return [seed,+!!alternative,...result(baseline),...result(chosen),chosen.summary.formed.length,
      chosen.summary.rear,chosen.summary.hp];
  });
  writeFileSync(new URL('evaluation.csv',dir),'\uFEFF'+[header,...csv].map(r=>r.join(',')).join('\r\n')+'\r\n');
  console.log(summary);
}
if(isMainThread && process.argv[2]==='--holdout'){
  assert.equal(process.argv.length,3);
  await holdout();
}else if(isMainThread){
  const seed=61335,dir=path('court-silver/');
  mkdirSync(dir,{recursive:true});
  const file=id=>new URL(id+'.json',dir);
  const plans=[10,11].flatMap(start=>[0,1,2,3,4,5].map(i=>({id:start+'-'+i,start,
    last:i===5?13:15,merge:i===1||i===3,stacks:i===2||i===3,right:i===4})));
  for(const [i,[aimFrom,cloudFrom,focus]] of [
    [10],[11],[10,12],[10,14],[10,null,[10,8]],[10,null,[11,7]],
    [10,null,[9,8]],[10,null,[10,6]],[11,null,[10,8]],[11,12]
  ].entries())plans.push({...plans[3],id:'aim-'+i,aimFrom,cloudFrom:cloudFrom??16,focus});
  for(const [i,focus] of [null,[10,8],[11,7],[9,8],[10,6],[11,5]].entries())
    plans.push({...plans[9],id:'late-'+i,aimFrom:11,focus});
  for(const [i,[base,focus,last,aimTo,final]] of [
    ['aim-2',[9,6],15,15,[10,7]],['aim-2',[11,5],15],['aim-2',[9,6],14],
    ['aim-2',[11,5],14],['aim-2',[10,6],14],['aim-2',null,13],
    ['aim-2',[9,6],15,13],['aim-2',[11,5],15,13],['aim-9',[9,6],14],
    ['aim-9',[11,5],14],['aim-9',[11,5],15],['aim-9',[9,6],15],
    ['late-5',[11,5],15,15,[9,4]],['late-5',[11,5],15,15,[10,8]],
    ['late-5',[11,5],15,15,[9,6]],['late-5',[11,5],14]
  ].entries())plans.push({...plans.find(p=>p.id===base),id:'end-'+i,focus,final,last,aimTo});
  const end=plans.find(p=>p.id==='end-2');
  plans.push({...end,id:'mix-buy',finish:'buy'});
  for(const [i,replace] of ['逻各斯','淬羽赫默','异客','霍尔海雅','鸿雪'].entries())
    plans.push({...end,id:'mix-field-'+i,finish:'field',replace});
  for(const [i,final] of [[9,6],[11,5],[10,8],[10,6],[9,4],[11,7]].entries())
    plans.push({...end,id:'mix-damage-'+i,finish:'damage',last:15,final});
  const tempo=read(path('court-02/extra/config.json')).tempo;
  const [flag,id,...extra]=process.argv.slice(2);
  assert.ok(!extra.length && (!flag || (flag==='--verify' && plans.some(p=>p.id===id))));
  const pending=plans.filter(p=>flag?p.id===id:!existsSync(file(p.id)));
  const workers=4;
  const groups=Array.from({length:workers},(_,i)=>pending.filter((_,j)=>j%workers===i));
  if(pending.length)await runBatch(import.meta.url,pending.map(()=>seed),workers,result=>{
    if(flag)assert.deepEqual(JSON.parse(JSON.stringify(result)),read(file(result.plan.id)));
    else writeFileSync(file(result.plan.id),JSON.stringify(result));
    console.log(result.summary);
  },{court:true,includeOffers:true,tempo,plans:groups});
  if(!flag)writeFileSync(file('summary'),JSON.stringify(plans.map(p=>read(file(p.id)).summary),null,2));
}else await playBatch(workerData.options.trial?compare:playPlan);
