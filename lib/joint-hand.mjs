import {actionReserve,fixed} from './joint-economy.mjs';
import {readFileSync} from 'node:fs';
const awards=JSON.parse(readFileSync(new URL('../client/data/joint-reserves.json',import.meta.url),'utf8'));
const ids=new Set([...awards.rewardItems,...awards.grantItems]);

// Additional time for a possible full read when no recruitment slot is free.
// This affects admission only. Charging it as a gesture would count it twice.
export function handReserve(ps,act){
  const base=actionReserve(ps,act);
  if(act.kind!=='equip'||ps.hand.length!==10||!ps.hand.every(Boolean))return base;
  return ids.has(ps.find(act.item)?.piece?.id)?fixed(base+30):base;
}
export function handStop(ps,act,left,floor){
  if(act.kind!=='equip')return null;
  const base=actionReserve(ps,act),budget=handReserve(ps,act);
  if(budget<=base||left<=fixed(floor+base)||left>fixed(floor+budget))return null;
  return {id:ps.find(act.item).piece.id,base,budget,free:ps.hand.filter(p=>!p).length,
          size:ps.hand.length,scan:30,left,floor};
}
