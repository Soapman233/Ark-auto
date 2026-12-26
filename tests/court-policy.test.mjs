import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const engine=new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url);
const options={skip:!existsSync(engine)};
const card=(id,uid)=>({id,uid,kind:'chess'});
const buy=idx=>({act:{kind:'buy',idx}});
const end={act:{kind:'end'}};
const plan=()=>({buys:[],kept:0,swaps:[]});

function state() {
  return {
    gd:{chess:id=>({name:id,tier:2,bonds:id==='甲'?['field']:[]}),isGolden:()=>false,
      bondIds:['field'],baseIdOf:id=>id,modeInactiveBonds:new Set(),
      bond:()=>({name:'精准',countMode:'BOARD',thresholds:[1]})},
    shop:{level:4,slots:[card('佩佩',1),card('Mon3tr',2),card('阿米娅',3),card('凛御银灰',4)]},
    hand:[null,null],board:new Map([['1,1',card('甲',5)]]),lp:10,funds:6,
    bonds:{field:{active:true,layers:100}},layers:{field:100},
    find(uid) { return {piece:this.hand.find(p=>p?.uid===uid)}; },
    activatedLayers(){return this.layers.field;},_legal:()=>true
  };
}

test('court entry requires a legal purchase or available core in the decision window',options,async()=>{
  const {courtStart,courtFeatures}=await import('../lib/court-policy.mjs');
  const ps=state();
  const decide=(r,actions=[buy(0),end])=>courtStart(r,ps,actions);
  for(const r of [6,13]) assert.equal(decide(r),null);
  for(const r of [7,12]) assert.equal(decide(r).x.length,courtFeatures.length);
  assert.equal(decide(9,[buy(1),end]),null);
  ps.hand[0]=card('霍尔海雅',8);
  assert.equal(decide(9,[buy(1),end]).round,9);
  ps.shop.level=3;
  assert.equal(decide(9),null);
  ps.shop.level=4;
  ps.offers=[{}];
  assert.equal(decide(9),null);
});

test('court purchases respect legal candidates, offers, spending limit and duplicate sales',options,async()=>{
  const {courtPick}=await import('../lib/court-policy.mjs');
  const ps=state(), record=plan();
  const choose=(...other)=>courtPick(ps,[end,...other],[2,1,0,-1],0,record);
  assert.equal(choose(buy(3)),0);
  ps.offers=[{}];
  assert.equal(choose(buy(0)),0);
  ps.offers=[];
  assert.equal(choose(buy(1),buy(0)),2);
  ps.hand[0]=ps.shop.slots[0];
  assert.equal(choose(buy(1),buy(2)),2);
  assert.equal(choose(buy(1)),0);
  assert.deepEqual(record.buys,['佩佩','阿米娅']);
  const sell=()=>courtPick(ps,[{act:{kind:'sell',uid:1}},end],[3,2],0,record);
  assert.equal(sell(),1);
  ps.hand[1]=card('佩佩',6);
  assert.equal(sell(),0);
  assert.equal(record.kept,1);
});

test('court swaps preserve active layers and equipment and require a legal tile',options,async()=>{
  const {fieldCourt}=await import('../lib/court-policy.mjs');
  const ps=state(), record=plan();
  ps.hand[0]=ps.shop.slots[0];
  fieldCourt(ps,record);
  const out=ps.board.get('1,1');
  ps.layers.field=ps.bonds.field.layers=10;
  out.items=['item'];
  fieldCourt(ps,record);
  out.items=[];
  ps._legal=()=>false;
  fieldCourt(ps,record);
  assert.deepEqual(record.swaps,[]);
  ps._legal=()=>true;
  ps.move=(uid,{row,col})=>{
    assert.equal(uid,1);
    ps.board.set([row,col].join(','),ps.hand[0]);
    ps.hand[0]=out;
    return {ok:true};
  };
  ps.find=uid=>uid===ps.board.get('1,1').uid?{area:'board'}:null;
  fieldCourt(ps,record);
  assert.deepEqual(record.swaps,[['甲','佩佩']]);
});
