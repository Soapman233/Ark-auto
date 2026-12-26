import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync,readFileSync} from 'node:fs';
import {alpha} from '../lib/models.mjs';
import {version} from '../lib/study.mjs';
import {rankScore} from '../lib/bond-ranker.mjs';

const strong='../.runtime/ark-full/ArkHarness/engines/hyouv-strong-v070/simulator/js/candidates.mjs';
const policyUrl='../runs/bond-training/court-10/policy.json';
const opts={skip:![strong,policyUrl,'../.runtime/engine/server/data.js','../.runtime/alpha/econ-v0.3.1',
  '../.runtime/alpha/training/econ/versions/v3_1_1/full/vocab.json']
  .every(f=>existsSync(new URL(f,import.meta.url)))};

// A constructed N20 round, using both projects' actual candidate generators.
// No model output, game action or requested direction is injected into Alpha.
async function scenario(){
  const {itemAdvice}=await import('../tools/ladder_item.mjs');
  const {controller10}=await import('../lib/ten-control.mjs');
  const {getVersionData}=await import('../.runtime/engine/server/data.js');
  const {GameData}=await import('../.runtime/engine/server/match/gamedata.js');
  const {PlayerState}=await import('../.runtime/engine/server/match/PlayerState.js');
  const {bannedChessForBonds,SharedPool}=await import('../.runtime/engine/server/match/pool.js');
  const {computeBonds}=await import('../.runtime/engine/server/match/bondsMeta.js');
  const {buildDeployMap}=await import('../.runtime/engine/server/match/board.js');
  const {actionsFor}=await import(strong);
  const policy=JSON.parse(readFileSync(new URL(policyUrl,import.meta.url),'utf8'));
  const data=getVersionData(version),modeId='mode_single_20';
  const model=await alpha('alpha_econ',data,null,modeId);
  const C=await import('../.runtime/alpha/training/econ/full/cands.mjs');
  const A=await import('../.runtime/alpha/training/econ/full/attn/attn.mjs');
  const {scoreLineup}=await import('../.runtime/alpha/training/econ/score7.mjs');
  const net=A.loadAttn(model.net);
  const tokenize=await A.makeTokenizer({REPO:process.env.SP_REPO,C,V:C.vocab(data)});

  const gd=new GameData(data,modeId);
  let uid=0;
  const stageId='act3autochess_m03',stage=gd.stage(stageId);
  const m={gd,modeId,round:8,phase:'PREP',stageId,stage,bossId:'boss_4',disabledBonds:['ursusShip'],
    staticInactiveBonds:gd.modeInactiveBonds,deployFieldOf:()=>'normal',nextUid:()=>++uid,
    deployMapFor:()=>buildDeployMap(stage,{field:'normal'}),prepMapChars:()=>[],nextEnemiesFor:()=>[],
    arkLastRound:{round:7,before:{bonds:{}},bonds:{}}};
  m.bannedChess=bannedChessForBonds(gd,m.disabledBonds,m.staticInactiveBonds);
  m.pool=new SharedPool(gd,{banned:m.bannedChess});
  m.bondPlayable=id=>gd.visibleChess.some(k=>m.pool.has(k)&&gd.chess(k).bonds.includes(id));
  const ps=new PlayerState(m,{playerId:'test',isBot:true,seat:0,connected:true});
  model.setup(m,ps);
  ps.lp=18;
  ps.funds=0;
  ps.bandId='band_bonus';
  ps.shop={level:4,upgradePrice:11,freeRefreshes:0,frozen:false,refreshPrice:1,slots:Array(5).fill(null)};
  ps.hand=Array(10).fill(null);
  ps.temp=Array(5).fill(null);
  ps._econLinks=new Map();
  ps.board.set('10,3',ps.newPiece('chess','chess_char_1_09_a',{dir:'RIGHT'}));
  ps.board.set('9,4',ps.newPiece('chess','chess_char_5_23_a',{dir:'RIGHT'}));
  ps.temp[4]=ps.newPiece('item','chess_item_5_04_e_a');
  ps.bonds=computeBonds(gd,ps);
  const s=model.stateOf(ps);
  s.lastScore=scoreLineup(gd,ps,{round:m.round,enemies:0,bossId:m.bossId,breakdown:false});

  // Independent baseline with the entire Alpha action space and the original
  // court-10 controller. The bridge uses only the chosen item's candidates.
  const ctx=C.context(m,ps);
  const cands=C.enumerate(m,ps,ctx,'econ').filter(c=>c.act.kind!=='sell'||ps.find(c.act.uid)?.piece?.kind!=='item');
  const tk=tokenize(m,ps,ctx,s.st,'econ',s.lastScore,cands);
  const {logits}=A.forward(net,tk.ti,tk.tf,tk.ptr,cands,tk.tp);
  const i=logits.indexOf(Math.max(...logits));
  const points={},j=controller10({model:policy},points).pick(m.round,m,ps,cands,logits,i,{});
  const prior=cands[i].act;
  assert.deepEqual(prior,{kind:'equip',item:3,target:1});
  assert.deepEqual(cands[j].act,{kind:'equip',item:3,target:2});
  assert.equal(points.ten.item.plan,'item');
  const gap=logits[i]-logits[j],score=rankScore(policy.nets.item,points.ten.item.state.x);
  const state={config:{modeId,version},match:{round:m.round,stageId,bossId:m.bossId,disabledBonds:[...m.disabledBonds]},
    self:ps.privateView()};
  const actions=actionsFor(m,ps,{},state.self);
  const best=actions.findIndex(a=>a.t==='g.equip'&&a.itemUid===prior.item&&a.targetUid===prior.target);
  const replay={m,ps,prior,active:false,chosen:null,itemSeen:false};
  const run=overrides=>itemAdvice({state,actions,best,canAct:true,replay,...overrides},policy);
  return {state,actions,best,replay,run,gap,score};
}

test('Alpha 0.3.1 restricted logits and decision match full inference on Strong actions',opts,async()=>{
  const {state,actions,run,gap,score,replay}=await scenario();
  const before=structuredClone({state,actions});
  const result=await run();
  const expected={t:'g.equip',itemUid:3,targetUid:2};
  assert.equal(result.stage,'selected');
  assert.equal(result.gap,gap);
  assert.equal(result.scores.item,score);
  assert.deepEqual(actions[result.index],expected);
  const reversed=[...actions].reverse();
  const again=await run({actions:reversed,best:reversed.findIndex(a=>a.t==='g.equip'&&a.targetUid===1)});
  assert.deepEqual(reversed[again.index],expected);
  assert.deepEqual({state,actions},before);
  assert.deepEqual(state.self,replay.ps.privateView());
});

test('no invented, duplicate, replacement or stale Strong action is returned',opts,async()=>{
  const {actions,best,replay,run}=await scenario();
  const old=actions[best],alt=actions.find(a=>a.t==='g.equip'&&a.targetUid===2);
  for(const rows of [[old],[old,alt,alt],[old,{...alt,replaceUid:7}],[old,{...alt,itemUid:4}],
      [old,old,alt],[{...old,replaceUid:7},alt]]){
    assert.equal((await run({actions:rows,best:0})).index,undefined);
  }
  assert.equal((await run({replay:{...replay,prior:{...replay.prior,target:2}}})).stage,'mismatch');
  for(const prev of [{chosen:'field'},{itemSeen:true},{active:true}]){
    assert.equal((await run({replay:{...replay,...prev}})).stage,'outside');
  }
  assert.equal((await run({canAct:false})).stage,'outside');
});

test('no scoring on a screen alone, inconsistent identities or estimated prior state',opts,async()=>{
  const {state,replay,run}=await scenario();
  assert.equal((await run({replay:undefined})).stage,'incomplete');
  for(const change of [
    s=>s.self.temp[4].id='chess_item_5_04_e_b',
    s=>s.self.board[0].uid=2,
    s=>s.self.shop.freeRefreshes++,
    s=>s.self.bonds[0].layers++,
    s=>s.config.modeId='mode_single_17',
  ]){
    const invalid=structuredClone(state);
    change(invalid);
    assert.equal((await run({state:invalid})).stage,'incomplete');
  }
  const {m,ps}=replay;
  m.arkLastRound.source='first-prep-delta';
  assert.equal((await run()).stage,'incomplete');
  delete m.arkLastRound.source;
  delete ps.board.get('9,4').boughtRound;
  assert.equal((await run()).stage,'incomplete');
  ps.board.get('9,4').boughtRound=8;
  delete ps._up.lastScore;
  assert.equal((await run()).stage,'incomplete');
});
