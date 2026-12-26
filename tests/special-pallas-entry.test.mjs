import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const opts={skip:!existsSync(new URL('../.runtime/engine/server/sim/dir.js',import.meta.url))};
const {entryPick}=opts.skip?{}:await import('../lib/special-pallas-entry.mjs');

function setup(owned=[]){
  const card=id=>({kind:'chess',id});
  const field=owned.map(card),state={mode:'entry'};
  const ps={
    board:new Map(field.map((p,i)=>[i,p])),hand:[null,null,null],lp:17,funds:10,
    gd:{chess:id=>({name:id.replace(/^★/,'')}),isGolden:id=>id.startsWith('★'),bond:()=>({noStack:false})},
    shop:{slots:[card('帕拉斯')],refreshPrice:1,upgradePrice:5,level:5},
    priceOf:()=>4,completesChessMerge:id=>owned.filter(n=>n===id).length===2,allChess:()=>field,
    bonds:{deputShip:{active:false,layers:0}},offers:[]
  };
  const m={bondPlayable:id=>id==='deputShip',pool:{entries:new Map([['帕拉斯',1]])}};
  const pick=(r,...kinds)=>entryPick(r,m,ps,
    kinds.map((kind,i)=>({act:{kind,idx:kind==='offer'?i:i-1}})),
    kinds.map((_,i)=>-i),0,Object.freeze({}),state);
  return {ps,m,pick,card,state};
}

test('the first Pallas purchase reserves a roll and tier five before committing',opts,()=>{
  const {ps,pick}=setup();
  ps.shop.level=4;
  ps.funds=9;
  assert.equal(pick(8,'level','buy'),0);
  ps.shop.freeRefreshes=1;
  assert.equal(pick(8,'level','buy'),1);
  assert.equal(pick(8,'level','buy'),0);
  ps.shop.level=5;
  ps.shop.freeRefreshes=0;
  ps.funds=4;
  assert.equal(pick(9,'refresh','buy'),0);
  ps.funds=5;
  assert.equal(pick(9,'refresh','buy'),1);
});

test('a visible reward can open a line at zero funds without altering the observed game',opts,()=>{
  const {ps,pick,card}=setup();
  ps.funds=0;
  ps.offers=[{slots:[card('客人'),card('帕拉斯')]}];
  const snapshot=structuredClone([ps.offers,ps.hand,ps.board,ps.shop]);
  assert.equal(pick(8,'offer','offer'),1);
  assert.equal(pick(8,'offer','offer'),0);
  assert.deepEqual([ps.offers,ps.hand,ps.board,ps.shop],snapshot);
  ps.offers[0].slots[0]=card('佩佩');
  assert.equal(pick(9,'offer','offer'),0);
});

test('Rosmontis needs existing support and a pool that can supply Pallas',opts,()=>{
  for(const [roster,expected] of [[[],0],[['罗比菈塔'],1],[['安哲拉'],1]]){
    const {ps,pick,m,card}=setup(roster);
    ps.shop.slots=[card('迷迭香')];
    assert.equal(pick(9,'refresh','buy'),expected);
    m.pool.entries.clear();
    assert.equal(pick(10,'refresh','buy'),0);
  }
});

test('one extra roll for a second Pallas is bounded across rounds and keeps purchase funds',opts,()=>{
  const {ps,pick}=setup(['★帕拉斯','迷迭香']);
  ps.shop.slots=[];
  ps.funds=4;
  assert.equal(pick(10,'level','refresh'),0);
  ps.funds=5;
  ps.shop.frozen=true;
  assert.equal(pick(10,'level','refresh'),0);
  ps.shop.frozen=false;
  assert.equal(pick(10,'level','refresh'),1);
  assert.equal(pick(11,'end','refresh'),0);
  for(const held of [['帕拉斯','迷迭香'],['★帕拉斯'],['★帕拉斯','迷迭香','帕拉斯']])
    assert.equal(setup(held).pick(11,'level','refresh'),0);
});

test('the specialist protects merges, reserve slots, health, stronger boards and the court',opts,()=>{
  const {ps,m,pick,card}=setup(['客人','客人']);
  ps.shop.slots.push(card('客人'));
  assert.equal(pick(9,'end','buy','buy'),0);
  assert.equal(pick(6,'end','buy'),0);
  assert.equal(pick(13,'end','buy'),0);
  ps.hand=[null];
  assert.equal(pick(8,'refresh','buy'),0);
  ps.hand.push(null);
  ps.lp=12;
  assert.equal(pick(8,'refresh','buy'),0);
  ps.lp=18;
  ps.bonds.other={active:true,layers:470};
  assert.equal(pick(8,'refresh','buy'),0);
  ps.bonds.other.active=false;
  m.bondPlayable=()=>false;
  assert.equal(pick(8,'refresh','buy'),0);
  assert.equal(setup(['佩佩','阿米娅','凛御银灰','Mon3tr']).pick(9,'refresh','buy'),0);
});
