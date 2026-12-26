import {test} from 'node:test';
import {existsSync} from 'node:fs';
import assert from 'node:assert/strict';

const opts={skip:!existsSync(new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url))};
const {pallasPick,sargonPick}=opts.skip?{}:await import('../lib/special-operators.mjs');
const {computeBonds}=opts.skip?{}:await import('../.runtime/engine/server/match/bondsMeta.js');

function table(units,mode){
  let uid=0;
  const card=id=>({id,kind:'chess',uid:++uid});
  const base=id=>id.replace(/^★/,'');
  const bonds={deputShip:{thresholds:[2,3]},sargonShip:{thresholds:[3],isCore:true},
    skillfulShip:{thresholds:[2]},other:{thresholds:[1]}};
  const ids={帕拉斯:['deputShip'],迷迭香:['deputShip'],佩佩:['sargonShip','skillfulShip'],
    异客:['sargonShip'],鸿雪:['sargonShip'],森蚺:['sargonShip'],隐德来希:['skillfulShip'],客人:['other']};
  const gd={baseIdOf:base,isGolden:id=>id.startsWith('★'),chess:id=>({name:base(id),bonds:ids[base(id)]}),
    bond:id=>bonds[id],bondIds:Object.keys(bonds),modeInactiveBonds:new Set()};
  const ps={gd,m:{bondPlayable:()=>true},funds:14,lp:17,shop:{level:5,slots:[],upgradePrice:10,refreshPrice:1},
    board:new Map(units.map((id,i)=>['9,'+(i+2),card(id)])),hand:[null,null,null],temp:[],
    deployCap:7,get deployCount(){return this.board.size;},_legal:()=>true,
    layers:{sargonShip:210,deputShip:175,skillfulShip:275,other:0},
    get bonds(){return computeBonds(gd,this);},
    priceOf:()=>4,
    allChess(){return [...this.board.values(),...this.hand,...this.temp].filter(Boolean);},
    completesChessMerge(id){return this.allChess().filter(p=>p.id===id).length===2;},
    find(uid){for(const [key,piece] of this.board)if(piece.uid===uid)return {key,piece};}
  };
  const state={mode};
  const pick=(r,kinds,uid=1)=>{
    const fn=mode==='merge'||mode==='level'?pallasPick:sargonPick;
    const cands=kinds.map(kind=>({act:{kind,idx:0,uid}}));
    return fn(r,ps.m,ps,cands,kinds.map((_,i)=>kinds.length-i),0,Object.freeze({}),state);
  };
  return {ps,card,state,pick};
}

test('Pallas upgrades five to six with an elite, a pending copy, Rosmontis and enough for the next shop',opts,()=>{
  const actions=['refresh','level','end'];
  const {ps,pick}=table(['★帕拉斯','帕拉斯','迷迭香'],'level');
  assert.equal(pick(10,actions),0);
  ps.funds=13;
  assert.equal(pick(12,actions),0);
  ps.funds=14;
  assert.equal(pick(12,actions),1);
  assert.equal(pick(12,actions),0);
  assert.equal(pick(13,actions),1);
  for(const units of [['帕拉斯','帕拉斯','迷迭香'],['★帕拉斯','帕拉斯'],['★帕拉斯','迷迭香']])
    assert.equal(table(units,'level').pick(12,actions),0);
});

test('merge branch rolls once for a pair and takes the immediate promotion across rounds',opts,()=>{
  const {ps,pick,card}=table(['帕拉斯','迷迭香'],'merge');
  ps.temp.push(card('帕拉斯'));
  const actions=['level','refresh','buy'];
  assert.equal(pick(11,actions),1);
  assert.equal(pick(11,actions),0);
  ps.shop.slots.push(card('帕拉斯'));
  assert.equal(pick(12,actions),2);
  assert.equal(pick(12,actions),0);
  ps.hand.fill(card('客人'));
  assert.equal(pick(13,actions),0);
});

test('the second Pallas elite must have a legal cell, and an existing pair is protected',opts,()=>{
  const {ps,pick,card}=table(['★帕拉斯','迷迭香'],'merge');
  const p=ps.hand[0]=card('★帕拉斯');
  ps._legal=()=>false;
  assert.equal(pick(13,['end','field'],p.uid),0);
  ps._legal=()=>true;
  assert.equal(pick(13,['end','field'],p.uid),1);
  assert.equal(pick(14,['bench','end']),1);
  assert.equal(ps.hand[0],p);
  assert.equal(ps.board.size,2);
});

test('Sargon hold previews actual removal without writing to engine state or replacing duplicates',opts,()=>{
  const {ps,pick}=table(['佩佩','鸿雪','异客'],'hold');
  const before=structuredClone([ps.board,ps.hand]);
  assert.equal(pick(13,['sell','refresh','end']),1);
  assert.equal(pick(13,['sell','refresh','end']),2);
  assert.equal(pick(13,['sell','refresh','end']),0);
  assert.equal(pick(14,['bench','end'],3),1);
  assert.deepEqual([ps.board,ps.hand],before);
  assert.equal(table(['佩佩','鸿雪','异客','佩佩'],'hold').pick(14,['sell','end']),0);
});

test('Sargon growth restores an inactive bond from hand and buys a guaranteed source promotion',opts,()=>{
  const {ps,pick,card}=table(['佩佩','鸿雪'],'grow');
  const p=ps.hand[0]=card('异客');
  assert.equal(ps.bonds.sargonShip.active,false);
  assert.equal(pick(11,['end','field'],p.uid),1);
  assert.equal(ps.bonds.sargonShip.active,false);
  ps.shop.slots=[card('鸿雪')];
  ps.temp.push(card('鸿雪'));
  assert.equal(pick(12,['refresh','buy']),1);
  ps.shop.slots[0].sold=true;
  assert.equal(pick(13,['refresh','buy']),0);
});

test('both branches respect low life, offers, ineligible pools, high rivals and the active court',opts,()=>{
  for(const mode of ['grow','merge']){
    const {ps,pick,card}=table(['佩佩','鸿雪','异客','迷迭香','客人'],mode);
    ps.shop.slots=[card(mode==='grow'?'鸿雪':'帕拉斯')];
    ps.temp.push(card('鸿雪'));
    const actions=['refresh','buy'];
    ps.lp=9;
    assert.equal(pick(12,actions),0);
    ps.lp=15;
    ps.offers=[{}];
    assert.equal(pick(12,actions),0);
    ps.offers=[];
    ps.m.bondPlayable=()=>false;
    assert.equal(pick(12,actions),0);
    ps.m.bondPlayable=()=>true;
    ps.layers.other=501;
    assert.equal(pick(12,actions),0);
    ps.layers.other=500;
    assert.equal(pick(12,actions),1);
    for(const unit of ['Mon3tr','凛御银灰','阿米娅'])ps.board.set(unit,card(unit));
    assert.equal(pick(13,actions),0);
  }
});
