// Snapshot taken before the first R14 action. Only prior placement logs,
 // the current inventory and active bonds are available at this point.
import {own,name} from './silver-line.mjs';

export const supportFeatures=['life','shop','skill','skillGain','bestOther','parts','court',
  'pastSilver','indigo','pallas','onFieldIndigo','onFieldPallas','elite','close','both'];
export function supportState(ps,review,court,rec){
  const skill=ps.bonds.skillfulShip?.active?ps.bonds.skillfulShip.layers:0;
  const other=Math.max(0,...Object.entries(ps.bonds).filter(([id,b])=>
    id!=='skillfulShip'&&b.active&&!ps.gd.bond(id).noStack).map(([,b])=>b.layers));
  const pieces=own(ps),held=new Set(pieces.map(p=>name(ps,p)));
  const board=new Set(rec.field.map(([n])=>n)),indigo='隐德来希',pallas='帕拉斯';
  const formed=c=>c.full&&c.behind==='凛御银灰';
  const x=[ps.lp,ps.shop.level,skill,skill-review.x[3],other,rec.held.length,
    +formed(rec.court),court.filter(formed).length,+held.has(indigo),+held.has(pallas),
    +board.has(indigo),+board.has(pallas),pieces.filter(p=>ps.gd.isGolden(p.id)).length,
    +(skill>=350&&skill<=500),+(board.has(indigo)&&board.has(pallas))];
  if(x.length!==supportFeatures.length||!x.every(Number.isFinite))throw Error('首领战输入无效');
  return {round:14,x};
}
