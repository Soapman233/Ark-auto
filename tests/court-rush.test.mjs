import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {courtImpact} from '../lib/court-outcome.mjs';

const engine=new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url);
const options={skip:!existsSync(engine)};
const load=()=>import('../lib/court-rush.mjs');
const core=['佩佩','阿米娅','Mon3tr'];
const card=(id,uid)=>({kind:'chess',id,uid});
const action=(kind,args={})=>({act:{kind,...args}});
const buy=idx=>action('buy',{idx});
const offer=idx=>action('offer',{idx});
const sell=uid=>action('sell',{uid});
const end=action('end'),level=action('level');
const log=()=>({kept:0,buys:[]});

function state() {
  return {
    gd:{chess:id=>({name:id.replace(/^★/,'')}),isGolden:id=>id.startsWith('★')},
    m:{pool:{entries:new Map(core.map(id=>[id,{left:2}]))}},
    shop:{level:4,upgradePrice:7,slots:[...core,'凛御银灰','霍尔海雅','迷迭香'].map(card)},
    hand:[null,card('阿米娅',10),null],
    board:new Map([['9,3',card('★霍尔海雅',11)]]),lp:10,funds:12,
    bonds:{preciShip:{active:true,layers:90},arcaneShip:{active:false,layers:110}},
    find(uid){return {piece:[...this.board.values(),...this.hand].find(p=>p?.uid===uid)};}
  };
}

test('the rush requires all three pool members and sees only valid buys in the decision window',options,async()=>{
  const {courtStart,courtFeatures}=await load();
  const ps=state(), entries=ps.m.pool.entries;
  const decide=r=>courtStart(r,ps,[buy(0),buy(0),buy(4),level,end]);
  for(const member of core){
    entries.delete(member);
    assert.equal(decide(9),null);
    entries.set(member,{left:2});
  }
  for(const r of [6,12])assert.equal(decide(r),null);
  for(const r of [7,11]){
    const decision=decide(r);
    assert.equal(decision.silver,false);
    assert.equal(decision.x.length,courtFeatures.length);
    assert.deepEqual(decision.x,[r,10,12,7,4,2,1,90,0,90,0,1,0,1,1,1]);
  }
  entries.set('凛御银灰',{left:1});
  assert.equal(decide(9).silver,true);
  ps.shop.level=3;
  assert.equal(decide(9),null);
  ps.shop.level=5;
  assert.equal(decide(9).round,9);
  ps.offers=[{slots:[]}];
  assert.equal(decide(9),null);
});

test('upgrade from four before buying when safe, wait until round ten at low life',options,async()=>{
  const {courtPick}=await load();
  const ps=state(),rec=log();
  const pick=(r,best=0)=>courtPick(ps,[end,buy(0),level],[3,2,1],best,rec,r);
  assert.equal(pick(9),2);
  assert.deepEqual(rec.level,{cost:7,funds:12,redirected:true});
  ps.lp=9;
  assert.equal(pick(9),1);
  assert.equal(pick(10),2);
  assert.equal(pick(11,2),2);
  assert.equal(rec.level.redirected,false);
  assert.equal(pick(12),1);
  ps.shop.level=5;
  assert.equal(pick(10),1);
  assert.equal(courtPick(ps,[end],[1],0,log(),9),0);
});

test('rewards prefer a legal missing component without consuming the purchase budget',options,async()=>{
  const {courtPick}=await load();
  const ps=state(),rec=log();
  ps.offers=[{slots:[card('Mon3tr',31),card('佩佩',32),card('阿米娅',33)]}];
  const pick=(...cands)=>courtPick(ps,[action('skipOffer'),...cands],[4,3,2,1],0,rec,9);
  assert.equal(pick(offer(0),offer(1),offer(2)),2);
  assert.equal(pick(offer(2),offer(0)),2);
  assert.equal(pick(offer(2)),0);
  assert.deepEqual(rec.rewards,['佩佩','Mon3tr']);
  assert.deepEqual(rec.buys,[]);
});

test('ordinary buys respect carry and SilverAsh conditions, redirect limits and round twelve cutoff',options,async()=>{
  const {courtPick}=await load();
  const ps=state(),rec=log();
  ps.shop.level=5;
  ps.board.clear();
  ps.bonds.preciShip.active=false;
  const pick=(...ids)=>courtPick(ps,[end,...ids.map(buy)],[4,3,2,1],0,rec,12);
  assert.equal(pick(3,4),0);
  ps.bonds.preciShip.active=true;
  assert.equal(pick(3,4),2);
  assert.equal(pick(2,1,0),3);
  ps.hand[0]=ps.shop.slots[0];
  assert.equal(courtPick(ps,[end,buy(3)],[1,0],0,log(),13),0);
  assert.equal(pick(3),1);
  assert.equal(pick(2),0);
  assert.deepEqual(rec.buys,['霍尔海雅','佩佩','凛御银灰']);
  const natural=log();
  assert.equal(courtPick(ps,[buy(2),end],[1,0],0,natural,10),0);
  assert.deepEqual(natural.buys,[]);
});

test('preserve each last copy, sell spare copies, and never invent an action',options,async()=>{
  const {courtPick}=await load();
  const ps=state(),rec=log();
  const pick=()=>courtPick(ps,[sell(10),sell(11),end,action('refresh')],[9,8,4,6],0,rec,10);
  assert.equal(pick(),3);
  assert.equal(courtPick(ps,[sell(10),sell(11)],[9,8],0,rec,10),0);
  ps.board.set('10,4',card('★阿米娅',12));
  assert.equal(pick(),0);
  assert.equal(rec.kept,1);
});

test('only same-round complete courts with real rear gains can claim a final high or capped bond',()=>{
  const row={
    rounds:[{bonds:{精准:999,奥术:999}}],
    court:[{round:9,full:true},{round:10,full:false},{round:11,full:true}],
    gains:{9:{self:{精准:9},rear:{精准:0,绝技:7}},10:{rear:{精准:10}}}
  };
  const empty={rounds:0,peak:0,rear:{},high:false,capped:false};
  assert.deepEqual(courtImpact(row),empty);
  assert.deepEqual(courtImpact({rounds:row.rounds}),empty);
  row.gains[11]={rear:{灵巧:5}};
  for(const [peak,high,capped] of [[0,false,false],[500,false,false],[501,true,false],[998,true,false],[999,true,true]]){
    if(peak)row.rounds[0].bonds.灵巧=peak;
    assert.deepEqual(courtImpact(row),{rounds:1,peak,rear:{灵巧:5},high,capped});
  }
});

test('sum valid receipts per bond while counting each contributing round once',()=>{
  const row={
    rounds:[{bonds:{精准:999}},{bonds:{精准:480,奥术:607,灵巧:999}}],
    court:[{round:12,full:true},{round:13,full:true},{round:14,full:false}],
    gains:{12:{rear:{精准:6,奥术:6}},13:{rear:{精准:8}},14:{rear:{灵巧:12}}}
  };
  assert.deepEqual(courtImpact(row),{rounds:2,peak:607,rear:{精准:14,奥术:6},high:true,capped:false});
});
