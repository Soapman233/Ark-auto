import {rankScore} from './bond-ranker.mjs';
import {outcome7,target7} from './seven-route.mjs';
import {stackLevel} from '../web/bond-levels.js';
export const plans8={elite:['merge','invest'],escape:['guard','exit'],side:['feed','pair']};
export const kindOf=plan=>Object.keys(plans8).find(k=>plans8[k].includes(plan));
export const rareNames=['聚合','萨尔贡','助力'];
export const escapeFeatures=['round','life','skill','bestOther','parts','goldPepe','goldAmiya','indigo',
  'pallas','stun','previousSilver','previousPepeCol','damage','lead','noCover','ordinary'];
export function escapeState(state,last){
  if(!state)return null;
  const x=state.x;
  const damage=last?Math.max(0,last.before.hp-last.hp):0;
  return {round:state.round,target:'灵巧',x:[...x,damage,x[2]-x[3],+!(x[7]||x[8]||x[9]),+!x[5]]};
}
export function choose8(m,kind,state){
  const {allowed,limit,rule}=m.policy[kind];
  const scores={};
  let plan=null,best=limit;
  for(const p of allowed){
    const score=rankScore(m.nets[p],state.x);
    scores[p]=score;
    if(score>best){plan=p;best=score;}
  }
  const x=state.x;
  if(kind==='elite'&&(x[13]||x[1]<15||
      (rule==='partial'&&x[9]>=3)||(rule==='control'&&(x[9]>=3||!x[10]))))plan=null;
  if(kind==='escape'){
    // Only the previous fight and the current board are available here.
    if(rule&&x[1]<=9)plan='exit';
    else if(rule==='cover'&&x[14]&&x[15]&&x[2]>=200&&x[4]===4)plan='guard';
    if(x[5]&&x[2]>=350&&x[1]>9)plan=null;
    if(plan==='exit'&&x[1]>12&&x[2]>=200)plan=null;
  }
  if(kind==='side'&&rule==='rare'&&!state.rare)plan=null;
  if(kind==='side'&&rule==='pair'&&state.rare)plan=null;
  // When both routes are still low, develop a second source together
  // with the first. Protect an established lead in the other situations.
  if(kind==='side'&&rule==='develop'&&!state.rare&&x[4]>=200)plan=null;
  return {plan,scores};
}
export function outcome8(g){
  const o=outcome7(g),b=o.bonds;
  const values=Object.keys(b).filter(n=>stackLevel(n,b[n])).map(n=>b[n]).sort((a,b)=>b-a);
  const elite=g.rounds.slice(0,12).some(r=>r.before.units.includes('★佩佩'));
  return {...o,elite,second:values[1]??0,rare:Math.max(...rareNames.map(n=>b[n]??0))};
}
export function target8(g,name){
  const {elite,second,rare}=outcome8(g);
  return {...target7(g,name),elite,second,rare};
}
