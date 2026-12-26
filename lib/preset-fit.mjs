import assert from 'node:assert/strict';

// Disjoint by catalog position, phase and replication. Rejection sampling
// tests ONLY the public opening and never visits the first shop.
export function windowFor(index,phase,replica=0){
  const part=['train','valid','probe'].indexOf(phase);
  assert.ok(Number.isInteger(index)&&index>=0&&index<20&&part>=0);
  assert.ok(Number.isInteger(replica)&&replica>=0&&replica<10);
  return 1840000000+replica*1000000+(part*20+index)*10000;
}

export function summarize(results){
  const count=fn=>results.reduce((sum,v)=>sum+Number(fn(v)),0);
  return {n:results.length,main:count(v=>v.win),both:count(v=>v.both),
    high:count(v=>v.both&&v.peak>500),targetHigh:count(v=>v.both&&v.target>500),
    targetLow:count(v=>v.target<200),active:count(v=>v.rounds.at(-1).active),
    formed:count(v=>v.formedRounds>0),endFormed:count(v=>v.rounds.at(-1).formed),
    formedBoth:count(v=>v.both&&v.rounds.at(-1).formed),
    success:count(v=>v.both&&v.target>500&&v.rounds.at(-1).formed),
    cap:count(v=>v.both&&v.target>=999&&v.rounds.at(-1).formed),
    double:count(v=>v.rounds.some(row=>row.double)),
    changed:count(v=>v.changes.length>0),guided:count(v=>v.overrides>0),
    max:Math.max(0,...results.map(v=>v.target)),total:count(v=>v.target)};
}

// Regularized linear regression on within-seed differences. Shared features
// let rare styles borrow information without using a validation outcome.
const utility=v=>8*Number(v.win)+12*Number(v.both)+4*Number(v.both&&v.peak>500)
  +9*Number(v.both&&v.target>500)+8*Number(v.both&&v.rounds.at(-1).formed)
  +5*Number(v.both&&v.target>=999&&v.rounds.at(-1).formed)
  +Math.min(3,v.formedRounds)*.4+v.target/500+v.passed*.05;

function features(ids,f){
  assert.ok(ids.includes(f.id));
  const x=[1,f.round/15,f.hp/20,Math.min(f.funds,20)/20,f.level/6,
    f.core/4,Number(f.active),f.gap/16,
    ...['buy','offer','field','end','level','refresh'].map(k=>Number(k===f.kind)),
    ...ids.map(id=>Number(f.id===id))];
  assert.ok(x.every(Number.isFinite));
  return x;
}
const dot=(w,x)=>w.reduce((t,n,i)=>t+n*x[i],0);
export function predict(model,f){
  assert.equal(model.kind,'preset-gate-v1');
  return dot(model.w,features(model.ids,f));
}

export function fit(rows,styles,replica=0){
  const ids=styles.map(s=>s.id),seen=new Set(),data=[];
  for(const {id,seed,phase,out} of rows){
    const start=windowFor(ids.indexOf(id),'train',replica);
    assert.ok(phase==='train'&&Number.isInteger(seed)&&seed>=start&&seed<start+10000&&!seen.has(seed));
    seen.add(seed);
    const {desktop,guided}=out;
    if(!guided.first)continue;
    assert.equal(guided.first.id,id);
    data.push({x:features(ids,guided.first),y:utility(guided)-utility(desktop)});
  }
  assert.ok(data.length,'没有可学习的干预');
  const w=Array(data[0].x.length).fill(0),l2=6;
  // Deterministic cyclic coordinate descent for least squares with L2 penalty.
  for(let pass=0;pass<100;pass++)for(let i=0;i<w.length;i++){
    let num=0,den=l2;
    for(const {x,y} of data){
      num+=x[i]*(y-dot(w,x)+x[i]*w[i]);den+=x[i]*x[i];
    }
    w[i]=num/den;
  }
  assert.ok(w.every(Number.isFinite));
  return {kind:'preset-gate-v1',ids,w,l2,examples:data.length,seedCount:seen.size,
    positive:data.filter(row=>row.y>0).length,negative:data.filter(row=>row.y<0).length};
}
