// Standalone, synthetic tests. No runtime, devices or game simulation.
import assert from 'node:assert/strict';
import {test} from 'node:test';
import {capturePending,applyPending} from '../tools/joint_pending_offer.mjs';
import {applyQuote} from '../tools/joint_timed_choice.mjs';

const chess = {kind:'chess',sold:false};
const item = {kind:'item',sold:false};
const sell = {act:{kind:'sell',uid:5}};
const equip = {act:{kind:'equip',item:9,target:6}};
const end = {act:{kind:'end'}};
const offer = {act:{kind:'offer',idx:1}};
const field = {act:{kind:'field',uid:5,to:{area:'board',row:1,col:3}}};

function player(slots=[chess]){
  return {
    hand:[{kind:'token',uid:3,id:'token'},{kind:'chess',uid:5,id:'ordinary'}],
    temp:[{kind:'item',uid:9,id:'tool'}],
    board:new Map([['1,0',{kind:'chess',uid:6,id:'onBoard'}]]),
    shop:{rewardOffer:{queued:0,slots}},equipHand:true,deployCount:1,
    privateView(){
      return {shop:this.shop,hand:this.hand,temp:this.temp,
              get nextEnemies(){throw Error('Not an action input');}};
    },
    handSlot(kind){
      const row=kind==='item'&&this.equipHand ? this.temp : this.hand;
      return row.findLastIndex(piece=>piece===null);
    },
    get offers(){throw Error('Do not inspect reward queues');},
    get m(){throw Error('Do not read match internals');},
  };
}

function choose(ps,action=sell,left=20,boss=false,canEnd=true){
  const cands=canEnd ? [end,action] : [action];
  const {index,quote}=applyQuote(ps,cands,cands.length-1,boss,left,[]);
  const result=applyPending(capturePending(ps),cands,index,quote,left,boss?26:12,ps.deployCount);
  assert.deepEqual(JSON.parse(JSON.stringify(result)),result);
  return {...result,quote};
}

test('each quote includes one current offer and Ready exactly once',()=>{
  for(const boss of [false,true]){
    for(const [action,kind,cost] of [[sell,chess,6.2],[equip,item,5.8]]){
      const ps=player([kind,kind,kind]);
      ps.shop.rewardOffer.queued=3;
      const base=(boss?26:12)+cost;
      const limit=Math.round((base+5.9)*10)/10;
      for(const offset of [-.001,0,.001]){
        const {index,pending:p,quote}=choose(ps,action,limit+offset,boss);
        assert.equal(index,offset<=0?0:1);
        assert.equal(p.veto,offset<=0);
        assert.equal(p.reason,action===sell?'handSale':'itemEquip');
        assert.equal(p.waiting,true);
        assert.equal(p.queued,3);
        assert.equal(p.base,base);
        assert.equal(p.extra,5.9);
        assert.equal(p.limit,limit);
        assert.equal(quote.veto,false);
      }
    }
  }
});

test('ordinary quote veto is final, prior award prices are preserved',()=>{
  const ps=player();
  ps.hand[1].id='chess_char_3_17_a';
  const late=choose(ps,sell,39);
  assert.equal(late.quote.veto,true);
  assert.equal(late.index,0);
  assert.equal(late.pending.veto,false);
  assert.equal(late.pending.proposed,0);
  assert.equal(choose(ps,sell,43).pending.limit,44.9);
  const equipment=player([item]);
  equipment.temp[0].id='chess_item_5_03_e_a';
  assert.equal(choose(equipment,equip,43).pending.limit,47.9);
  equipment.temp[0].id='chess_item_4_01_e_a';
  assert.equal(choose(equipment,equip,70).pending.limit,72.9);
});

test('mandatory picks, no end, empty deployment and field moves stay unchanged',()=>{
  for(const action of [field,offer,end,{act:{kind:'refresh'}}]){
    assert.equal(choose(player(),action,10).index,1);
  }
  const absent=choose(player(),sell,20,false,false);
  assert.equal(absent.pending.legalEnd,false);
  assert.equal(absent.pending.veto,false);
  assert.equal(absent.index,0);
  const empty=player();
  empty.deployCount=0;
  assert.equal(choose(empty).index,1);
  empty.deployCount=true;
  assert.equal(choose(empty).index,1);
  const cands=[sell,end];
  const prior=applyQuote(player(),cands,0,false,22,[]);
  assert.equal(applyPending(capturePending(player()),cands,0,prior.quote,22,12,1).index,1);
});

test('only unsold slots count and any open matching row unblocks the offer',()=>{
  const ps=player([chess,item]);
  assert.equal(choose(ps).index,0);
  assert.equal(choose(ps,equip).index,0);
  ps.temp.push(null);
  const free=choose(ps);
  assert.equal(free.index,1);
  assert.equal(free.pending.itemRoom,1);
  assert.equal(free.pending.waiting,false);
  ps.shop.rewardOffer.slots[1]={...item,sold:true};
  assert.equal(choose(ps).index,0);
  ps.hand.push(null);
  assert.equal(choose(ps).index,1);
  for(const slots of [[],[{...chess,sold:true}]]){
    assert.equal(choose(player(slots)).pending.waiting,false);
  }
  ps.shop.rewardOffer=null;
  assert.equal(choose(ps).pending.waiting,false);
});

test('wrong area, incompatible reward, ambiguous source and stale quotes never veto',()=>{
  assert.equal(choose(player([item])).index,1);
  assert.equal(choose(player(),equip).index,1);
  assert.equal(choose(player(),{act:{kind:'sell',uid:6}}).index,1);
  const ps=player();
  const q=choose(ps).quote;
  const check=(snapshot,quote,seconds=20,reserve=12)=>{
    const out=applyPending(snapshot,[end,sell],1,quote,seconds,reserve,1);
    assert.equal(out.index,1);
    assert.equal(out.pending.veto,false);
  };
  for(const diff of [{proposed:0},{name:'equip'},{seconds:NaN},{legalEnd:false},{veto:true},
                     {evidence:{...q.evidence,id:'other'}},{evidence:{...q.evidence,uid:6}}]){
    check(capturePending(ps),{...q,...diff});
  }
  check(capturePending(ps),null);
  check(capturePending(ps),q,NaN);
  check(capturePending(ps),q,20,26);
  ps.hand[0].uid=5;
  check(capturePending(ps),q);
  ps.hand[0].uid=3;
  ps.temp[0].uid=5;
  check(capturePending(ps),q);
  ps.hand[1]=null;
  check(capturePending(ps),q);
});

test('missing offer, slot state, room or identity stays unknown',()=>{
  for(const ps of [{},{privateView:null},player([{kind:'chess'}]),player([{kind:'unknown',sold:false}])]){
    const snap=capturePending(ps);
    assert.equal(snap.observed,false);
    assert.equal(snap.waiting,null);
  }
  const ps=player();
  ps.handSlot=()=>NaN;
  assert.equal(choose(ps).pending.waiting,null);
  ps.handSlot=()=>-1;
  delete ps.hand[1].id;
  // Missing identity makes applyQuote use the more expensive 39 s class.
  assert.equal(choose(ps,sell,42).index,1);
  delete ps.shop.rewardOffer;
  assert.equal(choose(ps).pending.observed,false);
  const shared=player([item]);
  shared.equipHand=false;
  assert.equal(choose(shared,equip).index,1);
});

test('snapshot and dispatch do not mutate or expose unrelated game data',()=>{
  const ps=player();
  const state=capturePending(ps);
  const cands=[end,sell];
  const {quote}=applyQuote(ps,cands,1,false,20,[]);
  const before=structuredClone([state,cands,quote]);
  ps.hand[1].uid=500;
  ps.shop.rewardOffer.slots=[];
  const p=applyPending(state,cands,1,quote,20,12,1).pending;
  assert.equal(p.veto,true);
  assert.equal(p.uid,5);
  assert.equal(p.slot,1);
  assert.deepEqual(before,[state,cands,quote]);
  assert.equal('hand' in p,false);
  assert.equal('temp' in p,false);
  assert.equal('slots' in p,false);
  assert.throws(()=>applyPending(state,cands,-1,quote,20,12,1),TypeError);
});
