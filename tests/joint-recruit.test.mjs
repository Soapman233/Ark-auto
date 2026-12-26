import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
import {handReserve,handStop,mimicBlocked,retest} from '../lib/joint-recruit.mjs';
import {chooseTrajectory,fitCalibration,evaluateScore,utility} from '../lib/joint-calibration.mjs';

function loadout(id,slots=0){
  const hand=Array.from({length:10},(_,n)=>n<slots?null:{kind:'chess',id:'b',uid:n+1});
  const carrier={kind:'chess',id:'a',uid:13},item={kind:'item',id,uid:17};
  const ps={hand,temp:[item],board:new Map([['3,3',carrier]]),gd:{
    baseIdOf:s=>s[0],mergeCount:()=>3,isGolden:s=>s.endsWith('gold')},
    find:uid=>({piece:uid===13?carrier:item})};
  return [ps,{kind:'equip',item:17,target:13}];
}
test('pager activation, original clock and full-hand extension are separate',()=>{
  const [ps,act]=loadout('chess_item_4_01_e_a');
  assert.equal(handReserve(ps,act),85);
  assert.equal(handStop(ps,act,67,12),null);
  assert.equal(handStop(ps,act,80.377,12).reason,'scan');
  assert.equal(handStop(ps,act,97,12).scan,30);
  assert.equal(handStop(ps,act,97.01,12),null);
  ps.hand[5]=null;
  assert.equal(handReserve(ps,act),55);
  assert.equal(handStop(ps,act,80.377,12),null);
});
test('item/command drafts preserve base estimate without charging a hand scan',()=>{
  for(const id of ['chess_item_4_15_e_a','chess_item_4_15_e_b','chess_item_5_06_e_a']){
    const [ps,a]=loadout(id);
    assert.equal(handReserve(ps,a),55);
    assert.equal(handStop(ps,a,88.177,26),null);
  }
});
test('mimic with no empty slot requires two normal copies and immediate merge',()=>{
  const [ps,a]=loadout('chess_item_5_03_e_a');
  assert.equal(handStop(ps,a,140,26).reason,'unknownRecruit');
  ps.hand[3].id='agold';
  assert.equal(mimicBlocked(ps,a).copies,1);
  ps.hand[3].id='a';
  assert.equal(mimicBlocked(ps,a),null);
  assert.equal(handStop(ps,a,140,26),null);
  assert.equal(handStop(ps,a,85,26).reason,'scan');
  ps.gd.mergeCount=()=>4;
  assert.equal(mimicBlocked(ps,a).copies,2);
});
test('retest includes blocked and scored paths, even when nothing was applied',()=>{
  const row={games:{planned:{logs:[{actions:[],original:'equip',chainStop:{budget:85}}]}}};
  assert.equal(retest(row),true);
  row.games.planned.logs[0].chainStop.budget=55;
  assert.equal(retest(row),false);
  row.games.planned.first={score:-4};
  assert.equal(retest(row),true);
});
const game={win:true,alive:true,hidden:true,logs:[{ready:true,left:21,margin:9}],target:220};
test('higher layers do not compensate a miss, loss or negative margin',()=>{
  assert.equal(utility(game,{...game,win:false,target:500}),-4);
  assert.equal(utility(game,{...game,logs:[{ready:false,left:30,margin:18}],target:500}),-4);
  assert.equal(utility(game,{...game,logs:[{ready:true,left:8,margin:-4}],target:500}),-3);
  assert.equal(utility(game,{...game,target:242}),.22);
});
test('calibration is monotone and cannot use held data or reused seeds',()=>{
  const e={...game,first:{score:2},changes:[{}],target:245};
  const r={batch:'replay',seed:22,games:{planned:game,specialist:e,explore:e}};
  const hash='c'.repeat(64);
  const cal=fitCalibration([r],hash);
  assert.ok(evaluateScore(cal,-2)<=evaluateScore(cal,2));
  assert.throws(()=>fitCalibration([r,r],hash));
  assert.throws(()=>fitCalibration([{...r,batch:'held'}],hash));
  assert.throws(()=>chooseTrajectory(cal,{...r,batch:'held'}));
  assert.equal(chooseTrajectory(cal,{...r,batch:'held',seed:23}),e);
});
test('client vectors retain the first decision, and exclude trajectory labels',()=>{
  const doc=JSON.parse(readFileSync(new URL('../client/data/squad-10-pressure-checks.json',import.meta.url),'utf8'));
  assert.equal(doc.pairs,180);assert.equal(doc.live,false);
  assert.equal(doc.groups.length,3);
  assert.equal(doc.cases.length,new Set(doc.cases.map(c=>c.seed)).size);
  for(const c of doc.cases){
    assert.equal(c.x[0],c.round);
    assert.equal(c.take,c.score>.25);
    assert.ok(!('utility' in c||'win' in c||'changes' in c));
  }
});
