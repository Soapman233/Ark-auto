import {test} from 'node:test';
import assert from 'node:assert/strict';
import {acceptTempo, tempoDecision, tempoFeatures} from '../lib/bond-tempo.mjs';

const level = {act:{kind:'level'}};
const refresh = {act:{kind:'refresh'}};
const buy = idx => ({act:{kind:'buy',idx}});

function player() {
  return {
    lp:16, funds:10, bandId:'band_bonus', round:{}, offers:[],
    shop:{level:3, upgradePrice:6, refreshPrice:2, freeRefreshes:0, slots:[
      {kind:'chess', id:'甲', price:2}, {kind:'chess', id:'乙', price:3},
      {kind:'chess', id:'丙', sold:true}, {kind:'item', id:'装备'}
    ]},
    gd:{chess:id=>({name:id}), isGolden:id=>id==='精锐', baseIdOf:id=>id,
      bond:id=>({noStack:id==='绝技'})},
    hand:[{id:'甲'},null,null], allChess:()=>[{id:'甲'},{id:'甲'},{id:'精锐'}],
    completesChessMerge:id=>id==='甲', countCopies:id=>id==='甲'?2:0,
    priceOf:s=>s.price, activatedLayers:()=>42,
    bonds:{精准:{active:true},绝技:{active:true},远见:{active:false}}
  };
}

test('tempo is limited to rounds 5–8 at shop level three without pending offers',()=>{
  const ps=player();
  const decide=r=>tempoDecision(r,ps,[level,refresh],[3,2],0);
  for (const r of [4,9]) assert.equal(decide(r),null);
  for (const r of [5,8]) assert.equal(decide(r).round,r);
  ps.offers=[{source:'merge'}];
  assert.equal(decide(6),null);
  ps.offers=[];
  for (const n of [2,4]) {
    ps.shop.level=n;
    assert.equal(decide(7),null);
  }
});

test('a merge takes precedence over higher-scoring non-merge actions when the model levels',()=>{
  const ps=player();
  const candidates=[refresh, buy(1), level, buy(0)];
  const d=tempoDecision(6,ps,candidates,[8,7,9,1],2);
  assert.deepEqual([d.original,d.replacement,d.alternative,d.card,d.merge],['level','buy',3,'甲',true]);
  assert.equal(d.x.length,tempoFeatures.length);
  assert.deepEqual(Object.fromEntries(tempoFeatures.map((name,i)=>[name,d.x[i]])),{
    round:6, lp:16, fundsAfterLevel:4, levelCost:6, freeSlots:2, pairs:1, elite:1,
    layers:42, activeStackable:1, modelLevels:1, isRefresh:0, isMerge:1,
    matchingCopies:2, actionCost:2, logitGap:8, firstPromotionAvailable:1
  });
});

test('compare legal purchases and rerolls with leveling in either direction',()=>{
  const ps=player(), candidates=[buy(1),refresh,level];
  const decide=(scores,best)=>tempoDecision(7,ps,candidates,scores,best);
  assert.equal(decide([2,1,3],2).alternative,0);
  assert.equal(decide([1,2,3],2).alternative,1);
  const purchase=decide([3,1,2],0);
  assert.deepEqual([purchase.card,purchase.alternative,purchase.replacement],['乙',2,'level']);
  const fv=(d,name)=>d.x[tempoFeatures.indexOf(name)];
  assert.equal(fv(decide([1,3,2],1),'actionCost'),2);
  ps.shop.freeRefreshes=1;
  ps.round['command:promote']=1;
  const reroll=decide([1,3,2],1);
  assert.deepEqual([reroll.original,reroll.card,reroll.alternative],['refresh',null,2]);
  assert.deepEqual(['actionCost','isRefresh','firstPromotionAvailable','modelLevels'].map(k=>fv(reroll,k)),[0,1,0,0]);
});

test('skip unavailable choices, sold cards, items and unrelated model actions',()=>{
  const ps=player(), end={act:{kind:'end'}};
  for (const options of [[],[level],[buy(0),refresh],[level,buy(2),buy(3),buy(99)],[end,level,refresh]]) {
    assert.equal(tempoDecision(6,ps,options,options.map(()=>1),0),null);
  }
});

test('tempo features clamp negative upgrade cost and reject non-finite inputs',()=>{
  const ps=player();
  ps.shop.upgradePrice=-2;
  const d=tempoDecision(5,ps,[level,refresh],[2,1],0);
  assert.ok(d.x.every(Number.isFinite));
  assert.equal(d.x[tempoFeatures.indexOf('levelCost')],0);
  assert.equal(d.x[tempoFeatures.indexOf('fundsAfterLevel')],ps.funds);
  assert.throws(()=>tempoDecision(5,ps,[level,refresh],[2,NaN],0),/无效的运营特征/);
});

test('merge-only confirmation permits just a predicted gain from buying a promotion instead of leveling',()=>{
  const promotion={original:'level',replacement:'buy',merge:true};
  assert.equal(acceptTempo(promotion,0.1,0.1,true),false);
  assert.equal(acceptTempo(promotion,0.11,0.1,true),true);
  for(const other of [
    {...promotion,merge:false}, {original:'refresh',replacement:'level',merge:false},
    {original:'buy',replacement:'level',merge:true}, {original:'level',replacement:'refresh',merge:false}
  ]){
    assert.equal(acceptTempo(other,0.21,0.1),true);
    assert.equal(acceptTempo(other,0.21,0.1,true),false);
  }
});
