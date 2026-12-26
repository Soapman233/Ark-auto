import {stackGoal,stackLevel} from '../web/bond-levels.js';

// Count a contribution only if the four positions and the credited rear
// receipt coincide. Track the same bond through the final settlement.
export function courtImpact(row) {
  const final=row.rounds.at(-1).bonds;
  const rear={};
  let rounds=0;
  for(const c of row.court??[]){
    if(!c.full) continue;
    const gains=Object.entries(row.gains?.[c.round]?.rear??{})
      .filter(([name,n])=>n>0 && stackLevel(name,n));
    if(!gains.length)continue;
    rounds++;
    for(const [name,n] of gains)rear[name]=(rear[name]??0)+n;
  }
  const peak=Math.max(0,...Object.keys(rear).map(name=>final[name]??0));
  return {rounds,peak,rear,high:peak>stackGoal.highAbove,capped:peak===stackGoal.cap};
}
