import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const opts={skip:!['.runtime/engine/server/data.js','runs/bond-training/court-10/policy.json']
  .every(file=>existsSync(new URL('../'+file,import.meta.url)))};
const withCalib={skip:opts.skip||!existsSync(new URL(
  '../.runtime/ark-full/ArkHarness/calib/board.m03.json',import.meta.url))};
const piece=(uid,id)=>({uid,id:'chess_char_'+id,kind:'chess',items:[]});
const board=(uid,id,row,col)=>({...piece(uid,id),row,col,dir:'RIGHT'});
const ready={t:'g.ready',ready:true};
const move={t:'g.move',uid:6,to:{area:'board',row:9,col:6},dir:'RIGHT'};
const sell={t:'g.sell',uid:1};
function state(round,lp=24,layer=24){
  const hand=Array(10).fill(null);
  hand[0]=piece(6,'4_08_a');
  hand[1]=piece(7,'5_23_a');
  return {config:{modeId:'mode_single_17'},
    match:{round,stageId:'act3autochess_m03',disabledBonds:['ursusShip'],bossId:'boss_4'},
    self:{bandId:'band_bonus',lp,funds:0,deployCap:8,canReady:true,hand,
      board:[board(1,'5_23_a',10,3),board(2,'5_06_a',9,4),board(3,'2_03_b',9,5),board(4,'1_04_a',9,6)],
      bonds:[{bondId:'sargonShip',active:true,layers:round===8?0:layer,count:3,tier:1}],
      shop:{level:4,upgradePrice:10,slots:[]}}};
}
const call=(step,s,actions=[ready,move],canAct=true)=>step({state:s,actions,best:0,canAct});

test('locked field model selects a calibrated, exact Strong action once per normal round',withCalib,async()=>{
  const {courtTen}=await import('../tools/ladder_ten.mjs');
  const step=courtTen();
  assert.equal(call(step,state(8)).stage,'record');
  const first=state(9), untouched=structuredClone(first);
  const info=call(step,first);
  assert.equal(info.stage,'selected');
  assert.equal(info.target,'萨尔贡');
  assert.ok(info.scores.field>0.3);
  assert.equal(info.plan,'field');
  assert.equal(info.index,1);
  assert.equal(info.reason,'layout');
  assert.deepEqual(first,untouched);
  assert.equal(call(step,first).index,undefined);
  assert.equal(call(step,state(13)).index,1);
  for(const r of [14,15])assert.equal(call(step,state(r)).index,undefined);
  // A field selection has priority over the fallback guard, as in controller10.
  assert.equal(call(step,state(15,12,600),[sell,ready]).avoidRemoval,undefined);
});

test('absent legal move, blocked terrain, no time and a non-ready proposal cannot move',opts,async()=>{
  const {courtTen}=await import('../tools/ladder_ten.mjs');
  const step=courtTen();
  call(step,state(8));
  const s=state(9);
  assert.equal(call(step,s,[move,ready]).index,undefined);
  assert.equal(call(step,s,[ready,move],false).index,undefined);
  assert.equal(call(step,s,[ready,{...move,dir:'LEFT'},{...move,uid:2}]).layoutUnavailable,true);
  const next=state(10);
  next.self.deployTiles={};
  assert.equal(call(step,next).index,undefined);
  const modal=state(11);
  modal.self.canReady=false;
  assert.equal(call(step,modal).index,undefined);
});

test('no fabricated item logits, no missing previous-round features, no rescoring after decline',opts,async()=>{
  const {courtTen}=await import('../tools/ladder_ten.mjs');
  const step=courtTen();
  assert.equal(call(step,state(9)).stage,'no_candidate');
  const item={t:'g.equip',itemUid:3,targetUid:4};
  assert.equal(call(step,state(10,12),[item,ready]).stage,'no_candidate');
  const decline=call(step,state(10,12));
  assert.equal(decline.stage,'declined');
  assert.equal(decline.index,undefined);
  assert.deepEqual(call(step,state(11)),decline);
  assert.equal(call(step,state(15,12,520),[sell,ready]).avoidRemoval,true);
});

test('guard only requests Strong re-ranking for R15 loss of an active stack above 500',opts,async()=>{
  const {courtTen}=await import('../tools/ladder_ten.mjs');
  const step=courtTen();
  for(const r of [13,14])assert.equal(call(step,state(r,12,510),[sell,ready]).avoidRemoval,undefined);
  assert.equal(call(step,state(15,12,500),[sell,ready]).avoidRemoval,undefined);
  const s=state(15,12,501);
  const risk=call(step,s,[sell,ready]);
  assert.equal(risk.plan,'protect');
  assert.equal(risk.avoidRemoval,true);
  assert.equal(risk.index,undefined);
  assert.equal(call(step,s,[sell,ready],false).avoidRemoval,undefined);
  assert.equal(call(step,s,[sell]).avoidRemoval,undefined);
  assert.equal(call(step,s,[{t:'g.sell',uid:4},ready]).avoidRemoval,undefined);
  const withdraw=idx=>({t:'g.move',uid:1,to:{area:'hand',idx}});
  assert.equal(call(step,s,[withdraw(5),ready]).avoidRemoval,true);
  assert.equal(call(step,s,[withdraw(1),ready]).avoidRemoval,undefined);
});
