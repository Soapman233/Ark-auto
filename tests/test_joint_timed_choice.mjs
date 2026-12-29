import assert from 'node:assert/strict';
import {test} from 'node:test';
import {applyQuote} from '../tools/joint_timed_choice.mjs';

const player = {hand:[], board:new Map(), deployCount:1,
  temp:[{kind:'item', uid:9, id:'chess_item_4_01_e_a'}]};
const equip = {act:{kind:'equip', item:9, target:5}};
const end = {act:{kind:'end'}};

test('reward allowance includes Ready, including exact equality', () => {
  for(const [boss,limit] of [[false,67],[true,81]]){
    for(const offset of [-.001,0,.001]){
      const {index,quote} = applyQuote(player,[end,equip],1,boss,limit+offset,[]);
      assert.equal(index,offset<=0 ? 0 : 1);
      assert.equal(quote.veto,offset<=0);
      assert.equal(quote.proposed,1);
      assert.equal(quote.seconds,limit);
    }
  }
  assert.throws(()=>applyQuote(player,[equip,end],0,false,NaN,[]),/clock/);
});

test('keep the only legal action and never end with an empty field', () => {
  for(const [ps,candidates] of [[player,[equip]],[{...player,deployCount:0},[equip,end]]]){
    const {index,quote}=applyQuote(ps,candidates,0,false,10,[]);
    assert.equal(index,0);
    assert.equal(quote.legalEnd,false);
    assert.equal(quote.veto,false);
  }
  for(const kind of ['offer','level','field','end']){
    assert.deepEqual(applyQuote(player,[end,{act:{kind}}],1,false,1,[]),{index:1,quote:null});
  }
});

test('the proposed slot determines the price', () => {
  const ps={...player,shop:{slots:[null,{id:'gear',kind:'item',sold:false}]}};
  const proposed={act:{kind:'buy',idx:1}};
  const {index,quote}=applyQuote(ps,[end,proposed],1,false,24.101,[]);
  assert.equal(index,1);
  assert.equal(quote.seconds,24.1);
  assert.equal(quote.evidence.slot,1);
});
