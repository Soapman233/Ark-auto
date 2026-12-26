import {own,ops,name,move,pepe} from './silver-line.mjs';

export const levelFeatures=['round','life','fundsAfter','cost','skill','other','elite','pepeVisible',
  'missingPepe','supports','logitGap','canMerge','spentAll','lifeLost'];
export const formed=c=>c.full&&c.behind==='凛御银灰';
const skill=ps=>ps.bonds.skillfulShip?.active?ps.bonds.skillfulShip.layers:0;

// Only inspect the redirect when it is about to happen. A regular economy
// choice to level up remains legal even if court collection is stopped.
export function levelCheckpoint(r,ps,cands,logits,best,picked,prev,first){
  if(r>9||best===picked||cands[picked].act.kind!=='level'||(prev.held.includes(pepe)&&prev.held.length>=2))return null;
  const hand=own(ps),members=new Set(hand.map(p=>name(ps,p)));
  const cost=ps.shop.upgradePrice;
  const other=Math.max(0,...Object.entries(ps.bonds).filter(([id,b])=>
    id!=='skillfulShip'&&b.active&&!ps.gd.bond(id).noStack).map(([,b])=>b.layers));
  const offered=cands.filter(c=>c.act.kind==='buy').map(c=>ps.shop.slots[c.act.idx])
    .filter(p=>p?.kind==='chess'&&!p.sold);
  const x=[r,ps.lp,ps.funds-cost,cost,skill(ps),other,hand.filter(p=>ps.gd.isGolden(p.id)).length,
    +offered.some(p=>name(ps,p)===pepe),+!members.has(pepe),
    ['阿米娅','Mon3tr','凛御银灰'].filter(n=>members.has(n)).length,
    logits[best]-logits[picked],+offered.some(p=>ps.completesChessMerge(p.id)),
    +(ps.funds===cost),first.x[1]-ps.lp];
  if(x.length!==levelFeatures.length||!x.every(Number.isFinite))throw Error('升本现场特征无效');
  return {round:r,x,original:cands[best].act.kind};
}

export function bossCheckpoint(ps,court){
  if(!court.some(formed))return null;
  return {round:14,life:ps.lp,shop:ps.shop.level,skill:skill(ps),formed:court.filter(formed).length};
}
// After returning to the normal lineup, only reposition a deployed Pepe.
// Do not displace another operator or spend a bench slot.
export function positionPepe(r,ps,rec){
  const p=ops(ps).find(u=>name(ps,u)===pepe);
  if(!p)return;
  const [col,dir]=r===14?[7,'DOWN']:[9,'RIGHT'];
  const key='9,'+col,occ=ps.board.get(key);
  if((occ&&occ!==p)||!ps._legal(p,9,col))return;
  if(occ===p&&p.dir!==dir&&!ps._roomForOutOfRange(p,key,dir))return;
  move(ps,p,key,dir,rec.moves);
}
