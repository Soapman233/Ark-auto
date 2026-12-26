import {computeBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {chess,name} from './silver-line.mjs';
import {stackGoal} from '../web/bond-levels.js';

// Simulate the immediate removal only. Never inspect future shop or battle results.
export function threatened(ps,act,sargon=false){
  if(!['bench','sell'].includes(act.kind))return [];
  const atRisk=Object.entries(ps.bonds).filter(([id,b])=>b.active&&!ps.gd.bond(id).noStack&&
    (sargon?id==='sargonShip'&&b.layers>=stackGoal.lowBelow:b.layers>stackGoal.highAbove));
  if(!atRisk.length)return [];
  const board=new Map(ps.board),hand=ps.hand.slice(),from=ps.find(act.uid);
  if(!chess(from?.piece)||!board.delete(from.key))return [];
  if(act.kind==='bench'){
    const i=hand.findIndex(q=>!q);
    if(i<0)return [];
    hand[i]=from.piece;
  }
  const after=computeBonds(ps.gd,{board,hand,m:ps.m,layers:ps.layers,bondCountBonus:ps.bondCountBonus});
  return atRisk.filter(([id])=>!after[id]?.active).map(([id,b])=>({target:ps.gd.bond(id).name,
    layers:b.layers,card:name(ps,from.piece)})).sort((a,b)=>b.layers-a.layers);
}
export function protectPick(r,ps,cands,logits,best,sargon=false){
  if(sargon?(r<13||r>15||ps.lp<10):r!==15)return;
  const lost=threatened(ps,cands[best].act,sargon);
  if(!lost.length)return;
  const alternative=cands.map((_,i)=>i).filter(i=>!['sell','bench'].includes(cands[i].act.kind))
    .sort((a,b)=>logits[b]-logits[a])[0];
  if(alternative===undefined)return;
  return {state:{...lost[0],round:r,lost},alternative};
}