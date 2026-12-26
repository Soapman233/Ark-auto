import {test} from 'node:test';
import assert from 'node:assert/strict';
import {openSix,delaySix,followSix,bossSix} from '../lib/silver-six.mjs';

const net=(n,b2)=>({features:Array(n),mean:Array(n).fill(0),scale:Array(n).fill(1),
  w1:[Array(n).fill(0)],b1:[0],w2:[0],b2});
const model={collect:net(26,0.5),build:net(19,0.5),support:net(15,0.8),
  policy:{collect:0,build:0.7,support:0.7,protect:true},
  parent:{collect:net(23,-1),build:net(18,-1),level:net(14,-1),policy:{open:1,resume:1,delay:1,protect:true}}};

test('Pepe can start a two-elite opening with a strong health reserve',()=>{
  const d={round:8,x:[8,17,4,0,5,2,38,0,0,0,0,1,0,1,0,1],visible:['佩佩']};
  assert.ok(openSix(model,d).take);
  for(const [i,n] of [[1,15],[5,1],[6,0],[7,1],[15,0]]){
    const x=[...d.x];x[i]=n;
    assert.equal(openSix(model,{...d,x}).take,false);
  }
  assert.equal(openSix(model,{...d,round:10}).take,false);
  assert.equal(openSix(model,null).take,false);
});

test('an all-in redirect gives way to a merge if no support is held',()=>{
  const x=[9,18,0,11,80,20,4,0,0,0,2,1,1,0];
  assert.ok(delaySix(model.parent,{x}).take);
  for(const [i,n] of [[9,1],[11,0],[12,0]]){
    const y=[...x];y[i]=n;
    assert.equal(delaySix(model.parent,{x:y}).take,false);
  }
});

test('a thin, low-health lineup can stop even with a positive old build score',()=>{
  const m={...model,parent:{...model.parent,build:net(18,2)}};
  const x=[15,5,13,131,106,52,-79,2,0,0,1,0,1,1,3];
  assert.equal(followSix(m,{eligible:true,x}).take,false);
  for(const [i,n] of [[0,16],[7,3],[8,1],[3,150]]){
    const y=[...x];y[i]=n;
    assert.ok(followSix(m,{eligible:true,x:y}).take);
  }
  assert.equal(followSix(m,{eligible:false,x}).take,false);
  assert.ok(followSix(model,{eligible:true,x:[17,5,18,86,34,88,2,2,0,1,0,0,0,1,0]}).take);
});

test('boss support needs life, a leading skill and room to cross 500',()=>{
  const route=(n,shop=5,life=9,other=200)=>bossSix(model,
    {x:[life,shop,n,100,other,4,1,2,1,1,1,1,5,1,1]}).route;
  for(const n of [350,500])assert.equal(route(n),'support');
  for(const n of [349,501,999])assert.equal(route(n),'normal');
  assert.equal(route(350,4),'position');
  assert.equal(route(350,5,8),'normal');
  assert.equal(route(350,5,9,351),'normal');
  assert.equal(bossSix(model,null).take,false);
});
