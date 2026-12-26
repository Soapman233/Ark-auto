import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
const opts={skip:!existsSync(new URL('../.runtime/engine/server/data.js',import.meta.url))};
const piece=(uid,id)=>({uid,id,kind:'chess',items:[]});
const board=(uid,id,col)=>({...piece(uid,id),row:10,col,dir:'RIGHT'});
const slot=(id,price)=>({kind:'chess',id,price,sold:false});
function state(round=9){
  return {
    config:{modeId:'mode_single_17'},
    match:{round,stageId:'act3autochess_m03',disabledBonds:['ursusShip'],bossId:'boss_4'},
    self:{bandId:'band_bonus',lp:17,funds:9,deployCap:8,hand:Array(10).fill(null),
      board:[board(1,'chess_char_1_19_a',3),board(2,'chess_char_4_01_b',4),
        board(3,'chess_char_5_01_a',5),board(4,'chess_char_1_07_a',7)],
      bonds:[{bondId:'lethaniaShip',active:true,layers:92,count:3,tier:1}],
      shop:{level:4,upgradePrice:3,slots:[null,slot('chess_char_2_07_a',2)]}}
  };
}

test('R10 uses two distinct first prep frames, respects observed HP, layers and elite units',opts,async()=>{
  const {shadow,layerSnapshot}=await import('../lib/ladder-shadow.mjs');
  const {controller9}=await import('../lib/nine-control.mjs');
  const before=layerSnapshot(state()),st=state(10);
  st.self.lp=15;
  st.self.bonds[0].layers=145;
  const {m,ps}=shadow(st,before);
  assert.equal(m.gd.raw.config.version.id,'act3autochess@V3_1_1');
  assert.equal(m.arkLastRound.round,9);
  assert.equal(m.hiddenBossId,null);
  assert.ok(!m.bondPlayable('ursusShip')&&m.bondPlayable('lethaniaShip'));
  assert.equal(ps.bonds.lethaniaShip.layers,145);
  const points={},c=controller9({only:'mid',force:'engine'},points);
  c.observe(m.round,m,ps,false);
  const {x,target}=points.nine.mid.state;
  assert.equal(target,'莱塔尼亚');
  assert.deepEqual([x[0],x[2],x[3],x[7],x[8],x[9]],[15,145,53,2,2,1]);
  assert.equal(shadow(st).m.arkLastRound,null);
  assert.equal(shadow(st,{...before,round:8}).m.arkLastRound,null);
  assert.equal(shadow(st,{...before,stageId:'act3autochess_m06'}).m.arkLastRound,null);
  st.self.lp=null;
  assert.equal(layerSnapshot(st),null);
  assert.equal(shadow(st,before).m.arkLastRound,null);
});

test('R6 shop indices, displayed price, offers, court picks and hypothetical swaps stay local',opts,async()=>{
  const {shadow}=await import('../lib/ladder-shadow.mjs');
  const {controller9}=await import('../lib/nine-control.mjs');
  const st=state(6);
  st.self.board=[board(1,'chess_char_2_05_a',3),board(2,'chess_char_3_09_a',4),
    board(3,'chess_char_1_07_a',5),board(4,'chess_char_1_04_a',7)];
  st.self.bonds=[];
  st.self.shop.slots=[null,slot('chess_char_5_07_a',2)];
  st.self.shop.rewardOffer={slots:[null,slot('chess_char_2_10_a',0)]};
  const original=structuredClone(st);
  const {m,ps}=shadow(st);
  assert.equal(ps.shop.slots[0],null);
  assert.equal(ps.priceOf(ps.shop.slots[1]),2);
  assert.equal(ps.offers[0].slots[1].price,0);
  const points={},c=controller9({only:'open',force:'commit'},points);
  c.observe(6,m,ps,false);
  assert.equal(points.nine.open.state.target,'谢拉格');
  const rec={moves:[]};
  assert.equal(c.pick(6,ps,[{act:{kind:'end'}},{act:{kind:'buy',idx:1}}],[1,0],0,rec),1);
  ps.hand[6]=piece(10,'chess_char_5_07_a');
  c.layout('before',6,ps,rec);
  assert.equal(rec.moves.length,1);
  assert.equal(ps.find(10).area,'board');
  assert.equal(ps.bonds.kjeragShip.active,true);
  assert.deepEqual(st,original);
});

test('invalid version, duplicate IDs and tiles are rejected',opts,async()=>{
  const {shadow}=await import('../lib/ladder-shadow.mjs');
  const st=state();
  st.config.version='unexpected';
  assert.throws(()=>shadow(st),/版本/);
  delete st.config.version;
  st.self.hand[3]=piece(1,'chess_char_2_05_a');
  assert.throws(()=>shadow(st),/身份/);
  st.self.hand[3]=null;
  st.self.board[0].col=4;
  assert.throws(()=>shadow(st),/位置/);
});
