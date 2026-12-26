import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const engine = new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url);
const options = {skip:!existsSync(engine)};
const card = (id,uid) => ({id,uid,kind:'chess'});
const sell = uid => ({kind:'sell',uid});
function fixture(layers=50) {
  const gd = {
    bondIds:['test'],modeInactiveBonds:new Set(),
    bond:()=>({name:'奇迹',countMode:'BOARD_AND_DECK',thresholds:[2]}),
    chess:id=>({name:id,bonds:['test']}),baseIdOf:id=>id,isGolden:()=>false
  };
  return {gd,hand:[null,card('乙',2),null],board:new Map([['1,1',card('甲',1)]]),
    bonds:{test:{active:true,layers}},layers:{test:layers},temp:[card('丙',3)]};
}

test('reserve counts unique bench and board members, ignoring the overflow row',options,async()=>{
  const {lostBonds}=await import('../lib/bond-reserve.mjs');
  const ps=fixture();
  const original=structuredClone(ps.hand);
  assert.deepEqual(lostBonds(ps,sell(2),50),[{name:'奇迹',layers:50}]);
  assert.deepEqual(ps.hand,original);
  assert.deepEqual(lostBonds(ps,sell(1),50),[]);
  assert.deepEqual(lostBonds(ps,sell(3),50),[]);
  assert.deepEqual(lostBonds(ps,sell(2),51),[]);
  ps.hand[0]=card('甲',4);
  assert.equal(lostBonds(ps,sell(2),50).length,1);
  ps.hand[2]=card('乙',5);
  assert.deepEqual(lostBonds(ps,sell(2),50),[]);
});

test('reserve takes the highest scoring safe action, leaving other decisions intact',options,async()=>{
  const {reserveChoice}=await import('../lib/bond-reserve.mjs');
  const ps=fixture(),log=[];
  const choices=[{kind:'end'},sell(2),{kind:'refresh'}].map(act=>({act}));
  assert.equal(reserveChoice(ps,choices,[1,4,3],1,50,log),2);
  assert.deepEqual(log,[{card:'乙',lost:[{name:'奇迹',layers:50}],alternative:'refresh'}]);
  assert.equal(reserveChoice(ps,choices,[1,2,3],2,50,log),2);
  assert.equal(reserveChoice(ps,choices,[1,4,3],1,51,log),1);
  assert.equal(log.length,1);
});
