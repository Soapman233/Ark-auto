import {collectState,buildState} from './silver-decisions.mjs';
import {rankScore} from './bond-ranker.mjs';

// Every network sees the state at its own action. The rule-based alternatives
// also define the downstream targets when training the earlier decisions.
export function openState(d){
  const {x,signal,ready}=collectState(d);
  const early=d.round===7&&x[1]>=16&&x[5]>=2&&x[6]>0&&x[7]===0&&x[15]===1&&
    d.visible.includes('Mon3tr');
  return {early,signal,ready,x:[...x,+early]};
}
export function delayRisk(level){
  const x=level.x;
  return x[1]<=12&&x[2]<=1;
}
export function resumeState(review){
  const {x,fast}=buildState(review);
  const developing=x[1]===4&&x[0]>=15&&x[3]>=75&&x[4]>=35&&x[10]===1;
  return {fast,developing,x:[...x,+developing]};
}
export function releaseCourt(boss){
  return !!boss&&boss.shop===4&&boss.life>=9&&boss.skill>=350&&boss.skill<750;
}
const pass={take:false,score:null};
export function startPlan(m,d){
  if(!d||d.round<7||d.round>9)return pass;
  const s=openState(d);
  const score=rankScore(m.collect,s.x);
  const {open,protect}=m.policy;
  return {take:((s.ready||s.early)&&score>open)||(protect&&s.signal),score};
}
export function delayPlan(m,level){
  if(!level)return pass;
  const score=rankScore(m.level,level.x);
  return {take:delayRisk(level)||score>m.policy.delay,score};
}
export function resumePlan(m,review){
  if(!review?.eligible)return pass;
  const s=resumeState(review);
  const score=rankScore(m.build,s.x);
  return {take:s.fast||score>m.policy.resume,score};
}
