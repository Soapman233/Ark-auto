import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {rankScore,validateRanker,checkHoldout} from './bond-ranker.mjs';
import {stages,styles,features,wants} from './lineup-policy.mjs';
import {stackGoal} from '../web/bond-levels.js';

const local=f=>fileURLToPath(new URL('../'+f,import.meta.url));
const last=v=>v.rounds.at(-1);
const success=v=>v.both&&last(v).formed;
const streak=v=>{
  let n=0;
  for(let i=v.rounds.length-1;i>=0&&v.rounds[i].formed;i--)n++;
  return n;
};
const lost=v=>v.formedRounds>0&&!last(v).formed;
const high=v=>v.both&&v.target>500;
const cap=v=>success(v)&&v.target>=999;
const dual=v=>v.rounds.some(r=>r.double);
const peak=v=>Math.max(...v.rounds.map(r=>r.count));
const quality=(v,k)=>{
  if(!v.win)return -10+v.passed*.02;
  if(!v.both)return -5;
  const score=1.2*Number(v.peak>500)+2*Number(high(v))+Number(v.target>=200)*.35+
    1.8*Number(success(v))+1.3*Number(cap(v))+.5*Number(dual(v));
  if(k==='build')return score+.18*peak(v)+.2*Math.min(v.formedRounds,4)+.2*last(v).count;
  if(k==='hold')return score+.14*Math.min(streak(v),6)-.6*Number(lost(v))+.18*last(v).count;
  return score+v.target/400+.08*Math.min(streak(v),5);
};
export const utility=(v,stage)=>quality(v,stage);
export function stats(list){
  const sum=fn=>list.reduce((n,v)=>n+Number(fn(v)),0);
  return {n:list.length,main:sum(v=>v.win),both:sum(v=>v.both),formed:sum(v=>v.formedRounds>0),
    end:sum(v=>last(v).formed),formedBoth:sum(success),lost:sum(lost),
    lasting:sum(v=>v.both&&streak(v)>=2),high:sum(v=>v.both&&v.peak>500),targetHigh:sum(high),
    low:sum(v=>v.target<200),targetSum:sum(v=>v.target),max:Math.max(0,...list.map(v=>v.target)),
    fullHigh:sum(v=>success(v)&&v.target>500),cap:sum(cap),double:sum(dual),
    changed:sum(v=>v.acted.length>0),eligible:sum(v=>Object.keys(v.events).length>0)};
}
export function compare(rows,choose,stage){
  const pairs=rows.map(r=>[r.out.base,choose(r)]);
  const base=stats(pairs.map(p=>p[0])),next=stats(pairs.map(p=>p[1]));
  const count=fn=>pairs.filter(([a,b])=>fn(a,b)).length;
  const mainLoss=count((a,b)=>a.win&&!b.win),bothLoss=count((a,b)=>a.both&&!b.both);
  const formedLoss=count((a,b)=>success(a)&&!success(b));
  const highLoss=count((a,b)=>high(a)&&!high(b)||cap(a)&&!cap(b)||a.both&&a.peak>500&&!(b.both&&b.peak>500));
  const safe=!mainLoss&&!bothLoss&&!formedLoss&&!highLoss&&next.lost<=base.lost&&next.double>=base.double;
  const improved=next.formedBoth>base.formedBoth||next.fullHigh>base.fullHigh||next.cap>base.cap||
    stage==='hold'&&(next.lasting>base.lasting||next.lost<base.lost)||
    stage==='stack'&&next.targetHigh>base.targetHigh;
  return {base,next,mainLoss,bothLoss,formedLoss,highLoss,safe,improved,pass:safe&&improved&&next.changed>=2};
}
export function examples(rows,k){
  assert.ok(stages.includes(k));
  const seeds=rows.map(r=>r.seed),samples=[];
  assert.equal(new Set(seeds).size,rows.length);
  for(const row of rows){
    assert.equal(row.phase,'train');
    const a=row.out.base,e=a.events[k];
    if(!e)continue;
    const b=row.out[k];
    assert.deepEqual(b.events[k],e);
    assert.deepEqual(b.acted,[k]);
    assert.equal(e.x.length,features.length);
    assert.ok(e.x.every(Number.isFinite));
    samples.push({seed:row.seed,x:e.x,delta:quality(b,k)-quality(a,k)});
  }
  return {features,rule:'lineup-v1-'+k,rows:samples,seeds};
}
function train(data){
  const r=spawnSync(local('.runtime/training-cuda/Scripts/python.exe'),['-B','-X','utf8',local('tools/train_lineup.py')],
    {input:JSON.stringify(data),encoding:'utf8',windowsHide:true,timeout:120000,maxBuffer:8*1024*1024});
  if(r.error)throw r.error;
  assert.equal(r.status,0,r.stderr.slice(-900));
  const net=JSON.parse(r.stdout);
  const groups=styles.map((_,i)=>data.rows.filter(r=>r.x[features.length-styles.length+i]===1));
  net.support=groups.flatMap((rs,i)=>rs.length>=2?[i]:[]);
  net.threshold=.15;
  return net;
}
export function fitStages(trainRows,dev,{progress,save,read,missing}){
  const combo={},accepted={};
  assert.ok(dev.every(r=>r.phase==='dev'));
  assert.equal(new Set([...trainRows,...dev].map(r=>r.seed)).size,trainRows.length+dev.length);
  for(const k of stages){
    const data=examples(trainRows,k),file='model-'+k;
    const n=data.rows.length;
    const info={examples:n,positive:data.rows.filter(r=>r.delta>0).length,negative:data.rows.filter(r=>r.delta<0).length};
    progress('fit-'+k,info);
    if(!n){
      save('stage-'+k,{...info,pass:false,reason:'无干预机会'});
      continue;
    }
    const net=missing(file)?train(data):read(file);
    validateRanker(net,features);
    assert.equal(net.training.device,'cuda');
    assert.deepEqual(net.training.sourceSeeds,data.seeds);
    assert.deepEqual(net.training.seeds,data.rows.map(r=>r.seed));
    checkHoldout(net,dev.map(r=>r.seed),data.rule,stackGoal);
    save(file,net);combo[k]=net;
    const opportunities=dev.filter(r=>r.out.base.events[k]).length;
    const check=compare(dev,r=>{
      const e=r.out.base.events[k];
      return e&&wants(net,e)?r.out[k]:r.out.base;
    },k);
    const enough=n>=12&&opportunities>=5&&info.positive>0&&info.negative>0;
    const pass=check.pass&&enough;
    if(pass)accepted[k]=net;
    save('stage-'+k,{...info,...check,opportunities,enough,pass});
    progress('checked-'+k,{...info,pass,opportunities,changed:check.next.changed});
  }
  return {combo,accepted};
}

export function evaluate(test,{combo,accepted}){
  assert.ok(test.length&&test.every(r=>r.phase==='test'));
  const probes=[];
  for(const [k,net] of Object.entries(combo)){
    checkHoldout(net,test.map(r=>r.seed),'lineup-v1-'+k,stackGoal);
    const observed=test.flatMap(r=>r.out.base.events[k]?[r.out.base.events[k]]:[]);
    for(const e of [...observed,...net.checks]){
      probes.push({stage:k,x:e.x,score:rankScore(net,e.x),take:wants(net,e)});
    }
  }
  const group=rs=>Object.fromEntries(['combo','accepted'].map(k=>[k,compare(rs,r=>r.out[r.links[k]],'all')]));
  const all=group(test),selected=Object.keys(accepted);
  const eligible=!!selected.length&&all.accepted.pass;
  const summary={...all,selected,eligible,deployed:false,
    complete:group(test.filter(r=>!r.openPool)),open:group(test.filter(r=>r.openPool)),
    byStyle:styles.map(id=>({id,...group(test.filter(r=>r.id===id))}))};
  return {summary,handoff:{format:'lineup-handoff-v1',deploy:false,eligible,ids:styles,model:'econ-v0.3.0',
    selected,probes,nets:combo}};
}
