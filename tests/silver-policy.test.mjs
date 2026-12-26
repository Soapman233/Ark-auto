import {test} from 'node:test';
import assert from 'node:assert/strict';
import {startPlan,delayPlan,resumePlan,releaseCourt} from '../lib/silver-policy.mjs';

const net=(size,value)=>({features:Array(size),mean:Array(size).fill(0),scale:Array(size).fill(1),
  w1:[Array(size).fill(0)],b1:[0],w2:[0],b2:value});
const policy=(v=0)=>({policy:{open:1,delay:0,resume:1,protect:true},
  collect:net(23,v),level:net(14,v),build:net(18,v)});
const opening=()=>({round:7,x:[7,18,4,0,6,2,38,0,0,0,0,0,1,1,0,1],visible:['Mon3tr']});

test('early Mon3tr allows a score decision, never bypasses the score on its own',()=>{
  const d=opening();
  assert.ok(!startPlan(policy(1),d).take);
  assert.ok(startPlan(policy(1.01),d).take);
  for(const [i,n] of [[1,15],[5,1],[6,0],[7,1],[15,0]]){
    const q=opening();
    q.x[i]=n;
    assert.ok(!startPlan(policy(5),q).take);
  }
  d.x[8]=1;
  assert.ok(startPlan(policy(-3),d).take);
  d.round=10;
  assert.deepEqual(startPlan(policy(5),d),{take:false,score:null});
});
test('only an intercepted choice can return control to the economy model',()=>{
  const l={x:[9,12,1,11,80,39,2,0,1,2,4,0,0,4]};
  assert.ok(!delayPlan(policy(8),null).take);
  assert.ok(delayPlan(policy(-1),l).take);
  l.x[1]=13;
  assert.ok(!delayPlan(policy(0),l).take);
  assert.ok(delayPlan(policy(0.1),l).take);
  l.x[1]=12;
  l.x[2]=2;
  assert.ok(!delayPlan(policy(-1),l).take);
});
test('the second look is conditional on the public stage check',()=>{
  const r={eligible:false,x:[17,4,12,88,50,89,1,2,0,0,1,0,0,0,1]};
  assert.ok(!resumePlan(policy(5),r).take);
  r.eligible=true;
  assert.ok(!resumePlan(policy(1),r).take);
  assert.ok(resumePlan(policy(1.01),r).take);
  Object.assign(r.x,{1:5,3:151,6:0});
  assert.ok(resumePlan(policy(-2),r).take);
});
test('never break up a five-star shop court or a run already nearing the cap',()=>{
  const b={shop:4,life:9,skill:350};
  assert.ok(releaseCourt(b));
  assert.ok(releaseCourt({...b,skill:749}));
  for(const change of [{shop:5},{life:8},{skill:349},{skill:750}])assert.ok(!releaseCourt({...b,...change}));
  assert.ok(!releaseCourt(null));
});
