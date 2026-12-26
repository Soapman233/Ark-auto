import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {features,threshold} from './relay-sequence.mjs';
import {validateRanker,checkHoldout,rankScore} from './bond-ranker.mjs';
import {stackGoal} from '../web/bond-levels.js';

const rule='relay-sequence-v1';
const local=f=>fileURLToPath(new URL('../'+f,import.meta.url));
export function metrics(v){
  const last=v.rounds.at(-1),kept=v.rounds.filter(r=>r.retained>0);
  const gain=kept.filter(r=>r.growth>0);
  const pairs=v.changes.filter(c=>c.afterClear);
  let stayed=0,carried=0,growing=0;
  for(const c of pairs){
    const i=v.rounds.findIndex(r=>r.r===c.r);
    if(i<0||!v.rounds[i].uid.includes(c.uid))continue;
    stayed++;
    const next=v.rounds[i+1];
    if(next?.r!==c.r+1||!next.uid.includes(c.uid))continue;
    carried++;
    if(next.growth>0)growing++;
  }
  return {win:+v.win,both:+v.both,changed:+!!v.changes.length,
    paired:+!!pairs.length,stayed:+!!stayed,carried:+!!carried,growing:+!!growing,
    retainedRounds:kept.length,growthRounds:gain.length,peakCore:v.peakCore,
    formed:+!!v.formedRounds,formedBoth:+(last.formed&&v.both),
    keptTwo:+(v.both&&last.count>=2&&last.retained>=2),
    three:+(v.peakCore>=3),target:v.target,high:+(v.peak>500&&v.both),
    targetHigh:+(v.target>500&&v.both),cap:+(v.target>=999&&v.both&&last.formed),
    low:+(v.target<200),actions:v.changes.length+v.counters.layout};
}
// Extra operations have a cost. Progress credit is awarded only to clears.
export function utility(v){
  if(!v.win)return -18+v.passed*.02;
  if(!v.both)return -9;
  const x=metrics(v);
  return 2*x.high+3*x.targetHigh+2.5*x.formedBoth+2*x.cap+.55*x.keptTwo+.25*x.three+
    .24*x.carried+.25*x.growing+.09*Math.min(5,x.growthRounds)+x.target/550-.035*x.actions;
}
export function fitRelay(train){
  const seeds=train.map(r=>r.seed),rows=[];
  assert.equal(seeds.length,new Set(seeds).size);
  for(const {seed,phase,out:{base,full}} of train){
    assert.equal(phase,'train');
    if(!full.first)continue;
    rows.push({seed,x:full.first.x,delta:utility(full)-utility(base)});
  }
  assert.ok(rows.length>=12);
  const r=spawnSync(local('.runtime/training-cuda/Scripts/python.exe'),['-B','-X','utf8',local('tools/train_relay.py')],
    {input:JSON.stringify({features,rule,rows,seeds}),encoding:'utf8',windowsHide:true,timeout:120000,maxBuffer:8388608});
  if(r.error)throw r.error;
  assert.equal(r.status,0,r.stderr.slice(-900));
  const net=validateRanker(JSON.parse(r.stdout),features);
  assert.deepEqual(net.training.sourceSeeds,seeds);
  assert.deepEqual(net.training.seeds,rows.map(r=>r.seed));
  assert.equal(net.training.device,'cuda');
  return {...net,mode:'full',threshold,positive:rows.filter(r=>r.delta>0).length,negative:rows.filter(r=>r.delta<0).length};
}
export function compareRelay(valid,model){
  assert.ok(valid.every(r=>r.phase==='valid'));
  checkHoldout(model,valid.map(r=>r.seed),rule,stackGoal);
  for(const {out:{learned}} of valid){
    const act=!!learned.first&&rankScore(model,learned.first.x)>threshold;
    assert.equal(!!learned.changes.length,act);
  }
  function totals(rows,k){
    const out={n:rows.length,max:0,mainLoss:0,bothLoss:0,formedLoss:0,highLoss:0};
    for(const r of rows){
      const a=metrics(r.out.base),b=metrics(r.out[k]);
      for(const [key,x] of Object.entries(b))out[key]=(out[key]??0)+x;
      out.max=Math.max(out.max,b.target);
      if(a.win&&!b.win)out.mainLoss++;
      if(a.both&&!b.both)out.bothLoss++;
      if(a.formedBoth&&!b.formedBoth)out.formedLoss++;
      if(a.high&&!b.high||a.targetHigh&&!b.targetHigh||a.cap&&!b.cap)out.highLoss++;
    }
    return out;
  }
  const group=rows=>Object.fromEntries(['base','full','learned'].map(k=>[k,totals(rows,k)]));
  const overall=group(valid),a=overall.base,b=overall.learned;
  const pass=b.changed>=4&&!b.mainLoss&&!b.bothLoss&&!b.formedLoss&&!b.highLoss&&b.growing>0&&
    (b.formedBoth>a.formedBoth||b.targetHigh>a.targetHigh||b.cap>a.cap);
  return {overall,pass,deployed:false,byStyle:Object.fromEntries([...new Set(valid.map(r=>r.id))].map(id=>
    [id,group(valid.filter(r=>r.id===id))]))};
}
