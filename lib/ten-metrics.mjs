import {summarize} from './seven-route.mjs';
import {highOutside,outsidePeak} from './nine-metrics.mjs';
import {names} from './ten-choice.mjs';
import {stackGoal} from '../web/bond-levels.js';

export function score10(rows,k){
  const data=summarize(rows,k),both=rows.map(r=>r[k]).filter(o=>o.hidden);
  const sum=f=>both.reduce((t,o)=>t+f(o),0);
  const levels=names.map(t=>both.map(o=>o.bonds[t]??0)).flat();
  return {...data,otherHigh:sum(o=>+highOutside(o)),otherPeak:sum(outsidePeak),
    rareMid:levels.filter(v=>v>=stackGoal.lowBelow).length,
    rareNear:levels.filter(v=>v>=400).length,rareHigh:levels.filter(v=>v>stackGoal.highAbove).length,
    rareTotal:levels.reduce((a,b)=>a+b,0),
    rare: Object.fromEntries(names.map(t=>{
      const values=both.map(o=>o.bonds[t]??0);
      return [t,{mid:values.filter(v=>v>=200).length,near:values.filter(v=>v>=400).length,
        high:values.filter(v=>v>500).length,best:Math.max(0,...values),total:sum(o=>o.bonds[t]??0)}];
    }))};
}
export function retained({base:a,chosen:b}){
  if(a.win&&!b.win||a.hidden&&!b.hidden)return false;
  if(!a.hidden)return true;
  if(a.effective&&a.skill>500&&(!b.effective||b.skill<=500))return false;
  return a.high.every(t=>b.high.includes(t)&&(a.bonds[t]!==999||b.bonds[t]===999));
}
export function summary10(rows){
  return {base:score10(rows,'base'),chosen:score10(rows,'chosen'),selected:rows.filter(r=>r.plan).length,
    changed:rows.filter(r=>r.trajectory).length,regressions:rows.filter(r=>!retained(r)).map(r=>r.seed)};
}