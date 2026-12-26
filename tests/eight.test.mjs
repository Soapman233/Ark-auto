import {test} from 'node:test';
import assert from 'node:assert/strict';
import {outcome8,target8,escapeState,choose8,kindOf} from '../lib/eight-choice.mjs';

const model=(kind,rule='partial')=>({
  nets:{merge:{features:Array(14),mean:Array(14).fill(0),scale:Array(14).fill(1),b2:0.4,w1:[]}},
  policy:{[kind]:{rule,allowed:kind==='elite'?['merge']:[],limit:0}}
});

test('protect a formed early lineup even when the merge score is positive',()=>{
  const x=[8,17,4,11,6,1,1,131,62,3,1,0,0,1];
  assert.equal(choose8(model('elite',null),'elite',{x}).plan,null);
  x[13]=0;
  assert.equal(choose8(model('elite'),'elite',{x}).plan,null);
  x[9]=2;
  assert.equal(choose8(model('elite'),'elite',{x}).plan,'merge');
  x[1]=14;
  assert.equal(choose8(model('elite'),'elite',{x}).plan,null);
  assert.equal(kindOf('invest'),'elite');
});

test('a fragile lineup can switch to defence, with no reference to future losses',()=>{
  const state=escapeState({round:12,x:[12,18,264,173,4,0,0,0,0,0,1,6]},{before:{hp:18},hp:18});
  const choose=()=>choose8(model('escape','cover'),'escape',state).plan;
  assert.equal(choose(),'guard');
  state.x[1]=9;assert.equal(choose(),'exit');
  state.x[1]=18;state.x[2]=380;state.x[5]=1;assert.equal(choose(),null);
  assert.equal(escapeState(null),null);
});

test('measure second-high and rare from active final bonds and use the start of battle for elite',()=>{
  const rounds=Array.from({length:15},(_,i)=>({before:{units:i===12?['★佩佩']:[]},
    bonds:{精准:501,奥术:501,萨尔贡:200,助力:100,聚合:199}}));
  const g={win:true,hiddenCleared:true,total:1501,rounds};
  assert.equal(outcome8(g).elite,false);
  rounds[11].before.units.push('★佩佩');
  const o=target8(g,'聚合');
  assert.equal(o.elite,true);assert.equal(o.rare,200);assert.equal(o.second,501);
  assert.equal(o.high,2);assert.equal(o.target,199);
  rounds[14].bonds={灵巧:999};
  assert.equal(outcome8(g).second,0);assert.equal(outcome8(g).rare,0);
});


test('secondary pursuit protects an established primary and still considers rare targets',()=>{
  const m=model('side','develop');
  m.policy.side.allowed=['pair'];
  m.nets.pair=m.nets.merge;
  const x=Array(14).fill(0),pick=rare=>choose8(m,'side',{x,rare}).plan;
  x[4]=199;
  assert.equal(pick(false),'pair');
  x[4]=200;
  assert.equal(pick(false),null);
  assert.equal(pick(true),'pair');
});
