import {test} from 'node:test';
import assert from 'node:assert/strict';
import {tempoPick} from '../lib/ten-tempo.mjs';

const card=id=>({id,kind:'chess'});
const moves=['level','refresh','end','buy','buy'].map((kind,i)=>({act:{kind,idx:i-3}}));
function setup(){
  const ps={board:new Map(),funds:9,hand:[null,null],
    gd:{chess:id=>({name:id})},shop:{level:4,upgradePrice:4,refreshPrice:1,
      slots:[card('泡泡'),card('黑键')]},
    completesChessMerge:id=>id==='泡泡',priceOf:p=>p.price??3};
  const rec={};
  const pick=(plan='buy',best=0,r=7,target='萨尔贡',cands=moves)=>
    tempoPick({target},plan,r,ps,cands,[10,9,8,7,6],best,rec);
  return {ps,rec,pick};
}

test('a confirmed target merge takes precedence over a first copy and can use a full hand',()=>{
  const {ps,pick,rec}=setup();
  ps.shop.slots[1]=card('鸿雪');
  ps.hand=[card('泡泡'),card('泡泡')];
  assert.equal(pick(),3);
  assert.deepEqual(rec.tenTempo,{from:'level',to:'buy',level:4,card:'泡泡',merge:true});
  assert.equal(pick(),0);
});

test('only new key operators have priority when no immediate promotion is possible',()=>{
  for(const [target,n] of [['萨尔贡','佩佩'],['助力','迷迭香'],['聚合','纯烬艾雅法拉']]){
    const {ps,pick}=setup();
    ps.shop.slots[0]=card(n);
    ps.hand[0]=card('空弦');
    assert.equal(pick('buy',0,9,target),0);
    ps.hand[0]=null;
    ps.board.set('10,3',card(n));
    assert.equal(pick('buy',0,9,target),0);
    ps.board.clear();
    assert.equal(pick('buy',0,9,target),3);
  }
});

test('a level is allowed only with an open slot and the reserve after rolling',()=>{
  const {ps,pick,rec}=setup();
  ps.shop.slots[0]=null;
  ps.funds=8;
  assert.equal(pick('level',1),1);
  ps.shop.freeRefreshes=1;
  ps.hand=[card('鸿雪')];
  assert.equal(pick('level',1),1);
  ps.hand[0]=null;
  assert.equal(pick('level',1),0);
  assert.deepEqual(rec.tenTempo,{from:'refresh',to:'level',level:4,cost:4});
});

test('do not overrule purchases, offers, a visible source or an unrelated merge',()=>{
  const {ps,pick,rec}=setup();
  assert.equal(pick('level',1,7,'聚合'),1);
  ps.shop.slots[0]=card('森蚺');
  assert.equal(pick('level',2),2);
  ps.shop.slots[0]=card('卡达');
  assert.equal(pick('level',3),3);
  ps.offers=[{slots:[]}];
  assert.equal(pick('level',2),2);
  ps.offers=[];
  assert.deepEqual(rec,{});
  assert.equal(pick('level',2),0);
});

test('never invent a buy or upgrade action and do not touch records on excluded rounds',()=>{
  const {ps,pick,rec}=setup();
  for(const r of [6,10])assert.equal(pick('buy',0,r),0);
  assert.equal(pick('buy',0,8,'萨尔贡',moves.slice(0,3)),0);
  ps.shop.slots[0].sold=true;
  assert.equal(pick(),0);
  assert.equal(pick('level',1,8,'萨尔贡',moves.slice(1)),1);
  ps.shop.slots[0].sold=false;
  ps.shop.slots[0].price=10;
  assert.equal(pick(),0);
  assert.deepEqual(rec,{});
});
