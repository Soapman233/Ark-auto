// Incremental policy. The old thresholds are evaluated on the same public
// data, so the new networks can learn exceptions without replay look-ahead.
import {rankScore} from './bond-ranker.mjs';
import {openState,resumeState,delayPlan,startPlan,resumePlan,releaseCourt} from './silver-policy.mjs';

export function entryFeatures(d){
  const {x}=openState(d);
  const offeredPepe=!!x[11],roomForMon=d.visible.includes('Mon3tr')&&x[4]>=6;
  const fit=d.round<=8&&x[1]>=16&&x[5]>=2&&x[6]>0&&x[7]===0&&!!x[15];
  const potential=fit&&(offeredPepe||roomForMon);
  const bundle=d.round<=8&&x[1]>=16&&offeredPepe&&d.visible.length>=2;
  return {x:[...x,+roomForMon,+potential,+bundle],potential,bundle};
}
export function followFeatures(r){
  const {x,fast}=resumeState(r);
  const closing=x[0]>=16&&x[3]>=80&&x[4]>=30&&x[6]<=10;
  return {x:[...x,+closing],fast,closing};
}
const no={take:false,score:null};
export function openSix(m,d){
  if(!d||d.round<7||d.round>9)return no;
  const prev=startPlan(m.parent,d);
  const {x,potential,bundle}=entryFeatures(d);
  const score=rankScore(m.collect,x);
  const trusted=prev.take&&(prev.score>m.parent.policy.open||x[1]>=16);
  const extra=potential&&(prev.score>0||score>m.policy.collect);
  return {score,take:trusted||extra||(bundle&&score>m.policy.collect)};
}
export function delaySix(parent,level){
  if(!level)return no;
  const prev=delayPlan(parent,level),x=level.x;
  // Don't sacrifice a legal merge for an all-in level with no support pieces.
  return {score:prev.score,take:prev.take||!!(x[11]&&x[12]&&!x[9])};
}
export function followSix(m,r){
  if(!r?.eligible)return no;
  const s=followFeatures(r),score=rankScore(m.build,s.x);
  const prev=resumePlan(m.parent,r);
  const thin=r.x[0]<16&&r.x[7]<3&&!r.x[8]&&r.x[3]<150;
  const proceed=prev.take||s.closing||(r.x[0]>=14&&score>m.policy.build);
  return {score,take:proceed&&!(m.policy.protect&&thin)};
}
export function bossRule(state){
  const x=state.x;
  const micro=releaseCourt(x[7]?{life:x[0],shop:x[1],skill:x[2]}:null);
  const ready=x[0]>=9&&x[2]>=200&&x[2]<=500&&x[2]>=x[4];
  const handoff=ready&&x[2]>=350&&!!x[6]&&!!x[14];
  return {micro,handoff,optional:ready&&!x[6]&&!!(x[8]||x[9])};
}
export function bossSix(m,state){
  if(!state)return {...no,route:'normal'};
  const {micro,handoff,optional}=bossRule(state);
  const score=rankScore(m.support,state.x);
  const route=micro?'position':handoff||(optional&&score>m.policy.support)?'support':'normal';
  return {score,take:route!=='normal',route};
}

export const supportPlan={base:true,track:true,keep:['隐德来希'],aim:true,center:false};
