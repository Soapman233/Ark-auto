import {actionReserve,fixed} from './joint-economy.mjs';
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';

const awards=JSON.parse(readFileSync(new URL('../client/data/joint-reserves.json',import.meta.url),'utf8'));
const recruit=new Set(['chess_item_4_01_e_a','chess_item_5_02_e_a',...awards.grantItems]);
function full(ps,act){
  return act.kind==='equip'&&ps.hand.length===10&&ps.hand.every(Boolean);
}
export function handReserve(ps,act){
  const base=actionReserve(ps,act);
  return full(ps,act)&&recruit.has(ps.find(act.item)?.piece?.id)?fixed(base+30):base;
}

// Same no-slot test as harness.core.execution.mimic_recruitment. Matching
// duplicates must be normal copies, even when the carrier is golden.
export function mimicBlocked(ps,act){
  if(!full(ps,act)||ps.find(act.item)?.piece?.id!=='chess_item_5_03_e_a')return null;
  const carrier=ps.find(act.target)?.piece;
  assert.ok(carrier?.kind==='chess');
  const baseId=ps.gd.baseIdOf(carrier.id),merge=ps.gd.mergeCount(baseId);
  const owned=[...ps.board.values(),...ps.hand,...ps.temp].filter(p=>p?.kind==='chess');
  const copies=owned.filter(p=>!ps.gd.isGolden(p.id)&&ps.gd.baseIdOf(p.id)===baseId).length;
  return copies>=2&&merge>1&&copies+1>=merge?null:{baseId,merge,copies};
}

export function handStop(ps,act,left,floor){
  if(!full(ps,act))return null;
  const base=actionReserve(ps,act),budget=handReserve(ps,act);
  if(budget<=base||left<=fixed(floor+base))return null;
  const mimic=mimicBlocked(ps,act);
  if(!mimic&&left>fixed(floor+budget))return null;
  return {id:ps.find(act.item).piece.id,base,budget,free:0,size:10,scan:30,left,floor,
    reason:mimic?'unknownRecruit':'scan',mimic};
}

// Resimulate the entire opening if any arm saw a full-hand candidate,
// including blocked equipment and every first specialist divergence.
// Until the first changed condition both deterministic policies coincide.
// The desktop same-price rule can substitute a purchase only, never equipment.
export function retest(row){
  return Object.values(row.games).some(g=>g.first||g.logs.some(r=>
    r.fullHand||r.original==='equip'&&r.chainStop?.budget>55||
    r.actions.some(a=>a.name==='equip'&&a.slotCount===0&&a.budget>5.8)));
}
