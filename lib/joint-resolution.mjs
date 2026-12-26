import {handReserve,mimicBlocked} from './joint-recruit.mjs';
import {selectExecutable} from '../tools/desktop_candidates.mjs';
import assert from 'node:assert/strict';

export function bonusPair(ps,base,act){
  if(ps.bandId!=='band_bonus'||![27,38.8].includes(base))return false;
  const rule=ps.gd.rewardOffer();
  const tier=Math.min(ps.shop.level+rule.tierOffset,rule.maxTier);
  if(base===27)return tier===2&&![...ps.m.disabledBonds,...ps.m.staticInactiveBonds].includes('miraShip');
  const main=ps.gd.baseIdOf(ps.shop.slots[act.idx].id);
  const pending=new Set();
  for(const p of [...ps.board.values(),...ps.hand,...ps.temp]){
    if(p?.kind!=='chess'||ps.gd.tierOf(p.id)!==tier)continue;
    const id=ps.gd.baseIdOf(p.id);
    if(id!==main&&ps.completesChessMerge(p.id))pending.add(id);
  }
  return pending.size>=2;
}

export function jointReserve(ps,act){
  const base=handReserve(ps,act);
  return act.kind==='buy'&&bonusPair(ps,base,act)?(base===27?32.9:44.7):base;
}

export function unavailable(ps,act){
  return !!mimicBlocked(ps,act)||act.kind==='equip'&&ps.find(act.item)?.piece?.id==='chess_item_5_06_e_a';
}

export function revisedPick(ps,cands,logits,best,current,left){
  const decision=selectExecutable(cands,logits,best,uid=>ps.find(uid)?.piece?.id);
  if(decision){
    (current.substitutions??=[]).push({...decision.candidateGuard,replacement:decision.action,
      probability:decision.probability,count:cands.length,left});
    best=decision.index;
  }
  const act=cands[best].act;
  if(act.kind==='buy'&&[32.9,44.7].includes(jointReserve(ps,act))){
    (current.mergeWindows??=[]).push({left,id:ps.shop.slots[act.idx].id,base:handReserve(ps,act),price:jointReserve(ps,act),
      level:ps.shop.level,band:ps.bandId,miracle:![...ps.m.disabledBonds,...ps.m.staticInactiveBonds].includes('miraShip')});
  }
  return best;
}

// Do not count a deadline auto-ready, a failed request, or a later victory
// as a successful receipt for a bot request.
export function* recordReady(ai,m,ps,r){
  const original=ps.setReady,declared=Object.hasOwn(ps,'setReady');
  ps.setReady=function(on){
    const state={on,round:m.round,phase:m.phase,alive:ps.alive,blocked:ps.tempBlocksReady,
      choice:!!ps.personalChoice,drafts:ps.commandDrafts?.length??0,offers:ps.offers?.length??0};
    const result=original.call(this,on);
    (r.receipts??=[]).push({...state,result});
    return result;
  };
  try{return yield* ai.strategy.prepEnd(m,ps);}
  finally{if(declared)ps.setReady=original;else delete ps.setReady;}
}
export function receiptOK(r){
  const proof=r.receipts?.[0];
  return !!(r.ready&&r.receipts?.length===1&&proof?.round===r.round&&proof.on===true&&
    proof.phase==='PREP'&&proof.alive===true&&!proof.blocked&&!proof.choice&&proof.drafts===0&&
    proof.result?.ok===true);
}
export function checkResolution(row,arm){
  const r=row;
  for(const change of r.substitutions??[]){
    assert.notEqual(arm,'standard');
    assert.ok(change.blocked>=1&&change.blocked<change.count);
    assert.equal(change.itemId,'chess_item_5_06_e_a');
    assert.ok(change.originalIndex!==change.selectedIndex&&change.probability<=change.originalProbability);
  }
  if(arm!=='standard')for(const a of r.actions){
    assert.ok(a.name!=='equip'||a.id!=='chess_item_5_06_e_a');
    if(a.budget===32.9)assert.ok(a.cost===27&&a.name==='buy');
  }
  assert.equal(r.receipts?.length,1);
  assert.equal(r.receipts[0].round,r.round);
  assert.equal(r.receipts[0].result.ok===true,r.ready);
}
