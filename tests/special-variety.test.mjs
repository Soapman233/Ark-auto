import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const opts={skip:!existsSync(new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url))};
const unit=id=>({kind:'chess',uid:id,id});
async function fixture(mode){
  const {varietyPick}=await import('../lib/special-variety.mjs');
  const names={arcaneShip:'奥术',docShip:'聚合'};
  const members={溯光星源:['arcaneShip'],遥:['docShip'],风絮:['docShip']};
  const gd={bond:id=>({name:names[id]}),chess:id=>({name:id,bonds:members[id]})};
  const m={disabledBonds:['preciShip','docShip'],bondPlayable:id=>id!=='lethaniaShip',
    arkLastRound:{bonds:{奥术:160,聚合:125},before:{bonds:{奥术:155,聚合:90}}}};
  const board=new Map(),ps={board,gd,m,lp:15,funds:7,hand:[null,null],
    shop:{slots:[unit('溯光星源'),unit('遥')]},priceOf:()=>4,
    completesChessMerge:()=>false,allChess:()=>[...board.values()],
    bonds:{arcaneShip:{active:true,layers:160},docShip:{active:true,layers:125}}};
  const cands=[{act:{kind:'refresh'}},{act:{kind:'buy',idx:0}},{act:{kind:'buy',idx:1}}];
  const state={mode},rec=Object.freeze({});
  const pick=(r=10)=>varietyPick(r,m,ps,cands,[5,4,2],0,rec,state);
  return {pick,state,cands,m,ps,board};
}

test('pivot uses observed combat gain, honors live add-ons and never alters the board',opts,async()=>{
  const {pick,state,cands,ps}=await fixture('pivot');
  const snap=()=>structuredClone([ps.hand,ps.shop,ps.board,ps.bonds,cands]);
  const before=snap();
  assert.equal(pick(),2);
  assert.equal(state.target,'聚合');
  assert.deepEqual(snap(),before);
  assert.equal(pick(),0);
  ps.shop.slots[1].sold=true;
  assert.equal(pick(11),0);
  ps.shop.slots[1]=unit('风絮');
  assert.equal(pick(11),2);
  assert.equal(pick(12),2);
  assert.equal(state.pivots,3);
});

test('only attempt a pivot with a restricted opening, active target and spare funds',opts,async()=>{
  for(const mutate of [
    ({m})=>{m.disabledBonds=[];},({m})=>{m.bondPlayable=()=>true;},
    ({m})=>{m.bondPlayable=()=>false;},({ps})=>{ps.lp=8;},
    ({ps})=>{ps.funds=6;},({ps})=>{ps.hand=[null];},
    ({ps})=>{ps.bonds.arcaneShip.active=false;ps.bonds.docShip.layers=501;},
    ({ps})=>{ps.offers=[{}];},({cands})=>{cands[0].act.kind='level';}
  ]){
    const f=await fixture('pivot');mutate(f);
    assert.equal(f.pick(),0);
    assert.deepEqual(f.state,{mode:'pivot'});
  }
});

test('focus prefers immediate merges and protects the last deployed source',opts,async()=>{
  const {pick,state,cands,ps,board}=await fixture('focus');
  assert.equal(pick(),0);
  ps.completesChessMerge=id=>id==='溯光星源';
  assert.equal(pick(),1);
  assert.equal(state.target,'奥术');
  board.set('0,1',unit('溯光星源'));
  cands[0].act={kind:'sell',uid:'溯光星源'};
  cands[1].act={kind:'bench',uid:'溯光星源'};
  cands[2].act={kind:'end'};
  assert.equal(pick(11),0); // projected 185
  ps.bonds.arcaneShip.layers=224;
  assert.equal(pick(11),2);
  board.set('0,2',{...unit('溯光星源'),uid:'copy'});
  assert.equal(pick(12),0);
  board.delete('0,2');
  assert.equal(pick(13),2);
  assert.equal(pick(14),0);
});
