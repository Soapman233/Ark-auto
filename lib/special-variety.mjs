import {pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {chess,name,ops,quartet} from './silver-line.mjs';
import {variety} from './eleven-variety.mjs';

// Only pivot into lines with a visible layer source. A piece sharing the
// affiliation alone is not enough to spend a reroll or a hand slot.
const generators={
  聚合:['纯烬艾雅法拉','遥','风絮','流明','夜莺'],
  奥术:['溯光星源','棘刺','夕','霍尔海雅','卡达'],
  迅捷:['引星棘刺','冻河','妮芙','焰尾'],
  伊比利亚:['引星棘刺','棘刺','旅骨','深靛'],
  谢拉格:['圣聆初雪','初雪','锏'],
  叙拉古:['荒芜拉普兰德','伺夜','复奏'],
  炎:['夕','风絮','烛煌'],
  奇迹:['遥','云迹','维娜·维多利亚']
};

// The baseline also probes this function. Only write to the caller's
// per-game scratch state, never mutate the economy, board or action log.
export function varietyPick(r,m,ps,cands,logits,best,rec,state){
  const pivot=state.mode==='pivot';
  if(!pivot&&state.mode!=='focus'||r<(pivot?8:10)||r>15||
     ps.lp<(pivot?13:10)||ps.offers?.length||state.lastPivot===r||
     (state.pivots??0)>=3)return best;
  const act=cands[best].act;
  const remove=act.kind==='sell'||act.kind==='bench',equip=act.kind==='equip';
  if(!remove&&!equip&&!['refresh','end'].includes(act.kind))return best;
  // This specialist is only trained on these public opening conditions.
  if(!m.disabledBonds.includes('preciShip')||m.bondPlayable('lethaniaShip'))return best;
  const field=ops(ps);
  if(quartet.every(n=>field.some(p=>name(ps,p)===n)))return best;
  const lines=[];
  for(const [id,b] of Object.entries(ps.bonds)){
    if(!b.active||b.layers>500||b.layers<(pivot?25:100))continue;
    const target=ps.gd.bond(id).name;
    if(!generators[target]||state.target&&state.target!==target||!m.bondPlayable(id))continue;
    const prev=m.arkLastRound;
    const gain=Math.max(0,(prev?.bonds[target]??0)-(prev?.before?.bonds[target]??0));
    lines.push({id,target,score:b.layers+(16-r)*gain});
  }
  if(!lines.length)return best;
  const pick=(i,target)=>{
    state.target=target;
    state.lastPivot=r;
    state.pivots=(state.pivots??0)+1;
    return i;
  };
  if(equip){
    // Reuse the conservative identity-card/letter transfer test, including
    // all protections for the existing recipient's established bonds.
    const change=variety(r,m,ps,cands,logits,best);
    return change&&lines.some(q=>q.target===change.target)?pick(change.i,change.target):best;
  }
  const supports=(p,line)=>generators[line.target].includes(name(ps,p))&&
    pieceBonds(ps.gd,p,ps.m?.rules).includes(line.id);
  if(remove){
    const p=field.find(p=>p.uid===act.uid);
    if(!p||field.some(q=>q!==p&&name(ps,q)===name(ps,p)))return best;
    const line=lines.filter(l=>supports(p,l)).sort((a,b)=>b.score-a.score)[0];
    if(!line||line.score<200||pivot&&!state.target)return best;
    const alternative=cands.map((_,i)=>i)
      .filter(i=>!['sell','bench'].includes(cands[i].act.kind))
      .sort((i,j)=>logits[j]-logits[i])[0];
    return alternative===undefined?best:pick(alternative,line.target);
  }
  if(r>(pivot?12:14))return best;
  const empty=ps.hand.filter(p=>!p).length;
  if(!empty)return best;
  const owned=ps.allChess();
  let offer;
  for(const [i,{act:a}] of cands.entries()){
    if(a.kind!=='buy')continue;
    const p=ps.shop.slots[a.idx];
    if(!chess(p)||p.sold||ps.priceOf(p)>ps.funds)continue;
    const merge=ps.completesChessMerge(p.id);
    // Pivot can add a new source. Focus invests only in immediate upgrades.
    if(!merge&&(!pivot||empty<2||ps.funds-ps.priceOf(p)<3||
       owned.some(q=>name(ps,q)===name(ps,p))))continue;
    for(const line of lines){
      if(!supports(p,line))continue;
      const score=line.score+Number(merge)*100;
      if(!offer||score>offer.score||score===offer.score&&logits[i]>logits[offer.i])
        offer={i,target:line.target,score};
    }
  }
  return offer?pick(offer.i,offer.target):best;
}
