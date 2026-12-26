import {stackGoal,stackLevel,stackProfile} from '../web/bond-levels.js';

export function outcome(row) {
  const bonds=row.rounds.at(-1).bonds;
  const p=stackProfile(bonds);
  const names=Object.entries(bonds).filter(([name,n])=>n===p.peak && stackLevel(name,n))
    .map(([name])=>name).join('、');
  const skill=bonds.灵巧??0;
  const win=row.win,hidden=win && row.hiddenCleared;
  const high=win && p.high>0;
  // Receiving a grant before the formation, on a different bond, or on
  // Pepe's own tile cannot qualify the formation as effective.
  const rounds=(row.court??[]).filter(c=>c.full && c.behind==='凛御银灰');
  const gains=rounds.map(c=>row.gains?.[c.round]?.rear?.灵巧??0).filter(n=>n>0);
  const silver=rounds.length>0,effective=gains.length>0;
  const effectiveHidden=hidden && effective;
  const skillHigh=win && skill>stackGoal.highAbove;
  return {seed:row.seed,total:row.total,p,names,skill,
    silverRounds:rounds.length,effectiveRounds:gains.length,rear:gains.reduce((a,b)=>a+b,0),
    wins:win,reached:!!row.hiddenReached,hidden,high,hiddenHigh:hidden && high,
    low:win && !high && !p.mid && p.low>0,mid:win && !high && p.mid>0,
    unclassified:win && !p.high && !p.mid && !p.low,
    multiHigh:win && p.high>=2,capped:win && p.capped>0,skillHigh,
    silver,silverOnly:silver && !effective,effective,effectiveHidden,
    effectiveHiddenHigh:effectiveHidden && skillHigh,
    effectiveHiddenCapped:effectiveHidden && skill===stackGoal.cap};
}

const counts=['wins','reached','hidden','high','hiddenHigh','low','mid','unclassified',
  'multiHigh','capped','skillHigh','silver','silverOnly','effective','effectiveHidden',
  'effectiveHiddenHigh','effectiveHiddenCapped'];

export function describe(rows,original) {
  const stats={games:rows.length};
  for(const key of counts){
    let gained=0,lost=0;
    rows.forEach((r,i)=>{
      if(r[key] && !original[i][key])gained++;
      if(!r[key] && original[i][key])lost++;
    });
    stats[key]=rows.filter(r=>r[key]).length;
    stats[key+'Gained']=gained;
    stats[key+'Lost']=lost;
    stats[key+'Net']=gained-lost;
  }
  const wins=rows.filter(r=>r.wins);
  const best=wins.slice().sort((a,b)=>b.p.peak-a.p.peak)[0];
  const bestSkill=wins.slice().sort((a,b)=>b.skill-a.skill)[0];
  return {...stats,bestPeak:best?.p.peak??null,bestSeed:best?.seed??null,
    bestSkill:bestSkill?.skill??null,bestSkillSeed:bestSkill?.seed??null,
    meanPeak:wins.length?wins.reduce((s,r)=>s+r.p.peak,0)/wins.length:null};
}
