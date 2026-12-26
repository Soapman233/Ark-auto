// Reconsider once, before the first economic action following round 9.
// The collected hand and all combat losses stay with either continuation.
export const reviewFeatures=['hp','shop','funds','skill','skillGain','bestOther','otherGap',
  'parts','silver','amiya','mon','full','supportOnBoard','hasStun','hpLost'];

export function reviewState(ps,decision,rec){
  const held=new Set(rec.held);
  const skill=ps.bonds.skillfulShip?.active?ps.bonds.skillfulShip.layers:0;
  const other=Math.max(0,...Object.entries(ps.bonds).filter(([id,b])=>
    id!=='skillfulShip'&&b.active&&!ps.gd.bond(id).noStack).map(([,b])=>b.layers));
  const field=new Set(rec.field.map(([name])=>name));
  const supports=['阿米娅','Mon3tr','凛御银灰'].filter(name=>field.has(name)).length;
  const x=[ps.lp,ps.shop.level,ps.funds,skill,skill-decision.x[6],other,other-skill,
    held.size,+held.has('凛御银灰'),+held.has('阿米娅'),+held.has('Mon3tr'),+rec.court.full,supports,
    +['迷迭香','卡达'].some(name=>field.has(name)),decision.x[1]-ps.lp];
  if(x.length!==reviewFeatures.length||!x.every(Number.isFinite))throw Error('第 9 回合复核特征无效');
  return {round:10,x};
}
