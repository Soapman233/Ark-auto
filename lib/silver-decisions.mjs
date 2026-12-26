import {rankScore} from './bond-ranker.mjs';

// Slots from opportunity(). No seed, shop preview beyond legal moves,
// battle result or stored future action participates in either decision.
export const extraEarly=['ready','skillLeads','rewardMon','rewardAmiya','rewardSilver','pepeSupport'];
export const extraLate=['skillLeads','fastStart'];
export function collectState(d){
  const x=d.x;
  const ready=!!x[8]||x[5]>=4;
  const leads=x[6]>0&&x[7]===0;
  const signal=ready&&leads&&!!x[15];
  return {ready,signal,x:[...x,+ready,+leads,...['Mon3tr','阿米娅','凛御银灰'].map(n=>+d.visible.includes(n)),+signal]};
}
export function buildState(review){
  const x=review.x;
  const leads=x[6]<=0;
  const fast=x[0]>=15&&x[1]===5&&leads&&(x[7]>=3||x[3]>=150);
  return {fast,x:[...x,+leads,+fast]};
}
export function collectDecision(model,d){
  if(!d||d.round>9)return {take:false,score:null};
  const {ready,signal,x}=collectState(d);
  const score=rankScore(model.collect,x);
  const {early,protect}=model.policy;
  return {score,take:ready&&(score>early||(protect&&signal))};
}
export function buildDecision(model,review){
  if(!review?.eligible)return {take:false,score:null};
  const {fast,x}=buildState(review);
  const score=rankScore(model.build,x);
  const {late}=model.policy;
  return {score,take:fast||score>late};
}
