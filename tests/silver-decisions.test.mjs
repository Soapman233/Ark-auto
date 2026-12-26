import assert from 'node:assert/strict';
import {test} from 'node:test';
import {collectState,buildState,collectDecision,buildDecision} from '../lib/silver-decisions.mjs';

const constant=(n,value)=>({features:Array(n),mean:Array(n).fill(0),scale:Array(n).fill(1),
  w1:[Array(n).fill(0)],b1:[0],w2:[0],b2:value});
const policy=(early,late,protect=true)=>({collect:constant(22,early),build:constant(17,late),
  policy:{early:0.5,late:1,protect}});
const opening=()=>({round:7,x:[7,18,4,0,4,4,79,0,0,0,0,0,1,1,0,1],visible:['Mon3tr']});
const review=()=>({eligible:true,x:[15,5,14,150,71,150,0,2,0,0,1,0,1,1,3]});

test('collection respects the cutoff, current cards and the round window',()=>{
  const d=opening();
  assert.deepEqual(collectState(d).x.slice(16),[1,1,1,0,0,1]);
  assert.ok(collectDecision(policy(-1,0),d).take);
  assert.ok(!collectDecision(policy(0.5,0,false),d).take);
  assert.ok(collectDecision(policy(0.51,0,false),d).take);
  d.x[5]=3;
  assert.ok(!collectDecision(policy(10,0),d).take);
  d.x[8]=1;
  assert.ok(collectDecision(policy(10,0),d).take);
  d.round=d.x[0]=10;
  assert.deepEqual(collectDecision(policy(10,0),d),{take:false,score:null});
  assert.deepEqual(collectDecision(policy(10,0),null),{take:false,score:null});
});

test('protection requires a positive leading skill and an owned stun operator',()=>{
  for(const [index,v] of [[6,0],[7,1],[15,0]]){
    const d=opening();
    d.x[index]=v;
    assert.ok(!collectDecision(policy(-1,0),d).take);
  }
});

test('fast continuation requires five shops, life, leading layers and parts or skill',()=>{
  assert.ok(buildDecision(policy(0,-1),review()).take);
  for(const [index,v] of [[0,14],[1,4],[6,1],[3,149]]){
    const r=review();
    r.x[index]=v;
    assert.ok(!buildState(r).fast);
    assert.ok(!buildDecision(policy(0,1),r).take);
    assert.ok(buildDecision(policy(0,1.01),r).take);
  }
  const r=review();
  r.x[3]=149;
  r.x[7]=3;
  assert.ok(buildState(r).fast);
  r.eligible=false;
  assert.deepEqual(buildDecision(policy(0,2),r),{take:false,score:null});
  assert.deepEqual(buildDecision(policy(0,2),null),{take:false,score:null});
});
