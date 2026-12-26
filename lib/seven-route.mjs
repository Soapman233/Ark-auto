import {rankScore} from './bond-ranker.mjs';
import {stackLevel,stackProfile} from '../web/bond-levels.js';

export const alternatives={court:['anchor','guard','relay'],variety:['guard','push']};

export function chooseRoute(model,kind,state){
  const {allowed,threshold,minLayers=270,stabilize}=model.policy[kind];
  const scores={};
  let plan=null,best=threshold;
  // Stay within the part of the R12 distribution used for the trials.
  if(kind==='variety'&&(state.layers<minLayers||state.layers>500||state.x[1]<6))
    return {plan,scores};
  for(const name of allowed){
    const score=rankScore(model.nets[kind+'-'+name],state.x);
    scores[name]=score;
    if(score>best){plan=name;best=score;}
  }
  // For a normal Pepe with no reliable per-round grant yet, also consider
  // buying a recurring source before the boss. Never override a high elite.
  if(kind==='court'&&stabilize){
    const [,life,skill,other,parts,elite,,indigo]=state.x;
    if(life>=15&&parts===4&&!elite&&!indigo&&skill>=100&&skill<200&&skill>=other)plan=stabilize;
  }
  return {plan,scores};
}

export function outcome7(g){
  const bonds=g.rounds.at(-1).bonds;
  const high=Object.keys(bonds).filter(n=>['high','capped'].includes(stackLevel(n,bonds[n])));
  let effective=0,streak=0,current=0,rear=0;
  for(const c of g.court??[]){
    const n=c.full&&c.behind==='凛御银灰'?g.gains?.[c.round]?.rear?.灵巧??0:0;
    if(n>0){effective++;current++;rear+=n;streak=Math.max(streak,current);}
    else current=0;
  }
  return {win:g.win,hidden:g.win&&g.hiddenCleared,bonds,peak:stackProfile(bonds).peak,
    high,skill:bonds.灵巧??0,effective,streak,rear};
}

export function target7(g,name){
  const o=outcome7(g);
  return {win:o.win,hiddenCleared:o.hidden,peak:o.peak,high:o.high.length,
    capped:stackProfile(o.bonds).capped,total:g.total,target:o.bonds[name]??0,
    streak:o.streak,rear:o.rear};
}
export function summarize(rows,key){
  const games=rows.map(r=>r[key]),won=games.filter(o=>o.win),hidden=won.filter(o=>o.hidden);
  const high=hidden.filter(o=>o.high.length);
  const counts={};
  for(const o of high)for(const n of o.high)counts[n]=(counts[n]??0)+1;
  const sum=f=>hidden.reduce((v,o)=>v+f(o),0);
  return {games:rows.length,wins:won.length,hidden:hidden.length,high:won.filter(o=>o.high.length).length,
    doubleHigh:high.length,multi:high.filter(o=>o.high.length>1).length,counts,
    kinds:Object.keys(counts).length,capped:sum(o=>+(o.peak===999)),
    formed:sum(o=>+(o.effective>0)),courtHigh:sum(o=>+(o.effective>0&&o.skill>500)),
    courtCap:sum(o=>+(o.effective>0&&o.skill===999)),streak:sum(o=>o.streak),effective:sum(o=>o.effective),
    rear:sum(o=>o.rear),peak:sum(o=>o.peak),skill:sum(o=>o.skill)};
}
