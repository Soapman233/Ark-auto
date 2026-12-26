import {summarize,target7} from './seven-route.mjs';
import {outcome8} from './eight-choice.mjs';
import {stackLevel,stackGoal} from '../web/bond-levels.js';

export const outside=n=>n!=='精准'&&n!=='灵巧';
export function outsidePeak(o){
  return Math.max(0,...Object.entries(o.bonds).filter(([n,v])=>outside(n)&&stackLevel(n,v)).map(([,v])=>v));
}
export const highOutside=o=>o.hidden&&o.high.some(outside);
export function target9(g,target){
  const o=outcome8(g);
  return {...target7(g,target),outside:outsidePeak(o),courtHigh:o.effective>0&&o.skill>stackGoal.highAbove};
}
export function score(rows,key){
  const data=summarize(rows,key),both=rows.filter(r=>r[key].hidden);
  const sum=fn=>both.reduce((v,r)=>v+fn(r[key],r),0);
  const layers=(o,r)=>o.bonds[r.target]??0;
  return {...data,otherHigh:sum(o=>+highOutside(o)),otherPeak:sum(outsidePeak),
    targetKept:sum((o,r)=>+(layers(o,r)>0)),targetMid:sum((o,r)=>+(layers(o,r)>=stackGoal.lowBelow)),
    targetHigh:sum((o,r)=>+(layers(o,r)>stackGoal.highAbove)),targetTotal:sum(layers)};
}
export function safe(rows,a,b){
  return !rows.some(({base:u,chosen:v})=>u.win&&!v.win||u.hidden&&!v.hidden||
    u.hidden&&u.peak===999&&v.peak!==999||u.hidden&&u.effective&&u.skill===999&&(!v.effective||v.skill!==999))
    &&['doubleHigh','multi','otherHigh','courtCap','courtHigh','kinds'].every(k=>a[k]>=b[k]);
}
