import test from 'node:test';
import assert from 'node:assert/strict';
import {bonusPair,recordReady,receiptOK} from '../lib/joint-resolution.mjs';
import {selectExecutable,chooseForDesktop,canUseEquipment} from '../tools/desktop_candidates.mjs';

test('coupon reserves slots for two picks and never replaces equipped gear',()=>{
  const act={kind:'equip',item:8,target:3};
  const target={kind:'chess',uid:3,items:[]};
  const own={shop:{level:4},hand:[target],board:[],temp:[{uid:8,id:'chess_item_4_15_e_b'},null,{}, {}, {}]};
  const req={phase:'econ',jointCandidateGuard:true,state:{config:{modeId:'mode_multi_normal'},self:own}};
  assert.equal(canUseEquipment(req,act),true);
  own.shop.level=3;
  assert.equal(canUseEquipment(req,act),false);
  own.shop.level=4;
  own.temp[1]={};
  assert.equal(canUseEquipment(req,act),false);
  own.temp[0].id='chess_item_4_15_e_a';
  assert.equal(canUseEquipment(req,act),true);
  assert.equal(canUseEquipment(req,{...act,replace:2}),false);
  target.items=['hat','bow'];
  assert.equal(canUseEquipment(req,act),false);
  req.state.config.modeId='mode_single_18';
  assert.equal(canUseEquipment(req,act),true);
});

const dice='chess_item_5_06_e_a';
const cands=[{kind:'equip',item:17,target:3},{kind:'equip',item:17,target:5},
  {kind:'sell',uid:8},{kind:'end'}].map(act=>({act}));
test('command filtering preserves original denominator, ordering and ties',()=>{
  const before=structuredClone(cands);
  const result=selectExecutable(cands,[103,104,102,102],1,()=>dice);
  assert.equal(result.index,2);
  assert.equal(result.candidateGuard.blocked,2);
  assert.deepEqual(result.candidateGuard.original,cands[1].act);
  assert.equal(result.probability,Math.exp(-2)/(Math.exp(-1)+1+Math.exp(-2)+Math.exp(-2)));
  assert.deepEqual(cands,before);
  assert.equal(selectExecutable(cands,[1,2,3,4],3,()=>dice),null);
  assert.throws(()=>selectExecutable(cands.slice(0,2),[1,2],1,()=>dice),/executable/);
});
test('only explicit joint economy requests can change and equipment ids must be unique',()=>{
  const req={phase:'econ',state:{config:{modeId:'mode_multi_normal'},
    self:{temp:[{uid:17,id:dice,kind:'item'}]}}};
  const run=()=>chooseForDesktop(req,cands,[2,1,1,1],0);
  assert.equal(run(),null);
  req.jointCandidateGuard=true;
  assert.equal(run().index,2);
  req.state.config.modeId='mode_normal';
  assert.equal(run(),null);
  req.state.config.modeId='mode_multi_funny';
  req.phase='board';
  assert.equal(run(),null);
  req.phase='econ';
  req.state.self.temp.push({...req.state.self.temp[0]});
  assert.throws(run,/Ambiguous/);
});
test('the opening budget is scoped to one of four joint modes and one device',()=>{
  const actions=[{kind:'buy',idx:0},{kind:'field',uid:3},{kind:'field',uid:9}].map(act=>({act}));
  const run=req=>chooseForDesktop(req,actions,[4,1,2],0);
  for(const modeId of ['mode_multi_funny','mode_multi_normal','mode_multi_hard','mode_multi_abyss']){
    for(const device of ['pc','adb']){
      const req={phase:'econ',jointCandidateGuard:true,jointOpeningMs:17000,
        state:{config:{modeId},match:{round:3},self:{deployCount:0}},
        jointOpeningBudget:{modeId,device,limits:{buy:device==='pc'?29300:28600}}};
      const result=run(req);
      assert.equal(result.action.uid,9);
      assert.equal(result.openingGuard.modeId,modeId);
      assert.equal(result.openingGuard.device,device);
      assert.equal(result.openingGuard.fieldCount,2);
      for(const change of [r=>r.state.match.round=4,r=>r.state.self.deployCount=1,r=>r.jointOpeningMs=5000,
        r=>r.jointOpeningMs=30000,r=>r.jointOpeningBudget.device='unknown',r=>delete r.jointOpeningBudget.modeId,
        r=>r.jointOpeningBudget.modeId=modeId==='mode_multi_funny'?'mode_multi_normal':'mode_multi_funny',
        r=>r.state.config.modeId=r.jointOpeningBudget.modeId='mode_multi_custom']){
        const bad=structuredClone(req);
        change(bad);
        assert.equal(run(bad),null);
      }
    }
  }
});
test('reward tiers, static inactivity and distinct other pairs constrain bonus extension',()=>{
  const ps={bandId:'band_bonus',gd:{rewardOffer:()=>({tierOffset:1,maxTier:6}),baseIdOf:x=>x[0],
    tierOf:x=>Number(x[1])},shop:{level:1,slots:[{id:'a2'}]},m:{disabledBonds:[],staticInactiveBonds:[]},
    hand:[],temp:[],board:new Map(),completesChessMerge:id=>id!=='d2'};
  const act={kind:'buy',idx:0};
  assert.ok(bonusPair(ps,27,act));
  ps.m.staticInactiveBonds.push('miraShip');
  assert.equal(bonusPair(ps,27,act),false);
  ps.hand=['a2','b2','b2','c3','d2'].map(id=>({id,kind:'chess'}));
  assert.equal(bonusPair(ps,38.8,act),false);
  ps.temp.push({id:'c2',kind:'chess'});
  assert.ok(bonusPair(ps,38.8,act));
  ps.bandId='band_amiya';
  assert.equal(bonusPair(ps,38.8,act),false);
});
test('ready proof excludes delayed, pending, duplicate and failed attempts',()=>{
  const ps={alive:true,setReady:()=>({ok:true})},before=ps.setReady;
  const ai={strategy:{*prepEnd(m,p){p.setReady(true);}}};
  const row={ready:true,round:15};
  [...recordReady(ai,{round:15,phase:'PREP'},ps,row)];
  assert.equal(ps.setReady,before);
  assert.ok(receiptOK(row));
  for(const fault of [{choice:true},{drafts:1},{round:14},{result:{ok:false}},{on:false},{alive:false}]){
    assert.equal(receiptOK({...row,receipts:[{...row.receipts[0],...fault}]}),false);
  }
  assert.equal(receiptOK({...row,receipts:[]}),false);
  assert.equal(receiptOK({...row,receipts:[...row.receipts,...row.receipts]}),false);
});
