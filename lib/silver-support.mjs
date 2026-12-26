// Post-test diagnostic: preserve the last copy of a desired stacker
// through the boss economy and swap only legal, non-priority units.
import {ops,own,name,chess,move,loc,aimPallas} from './silver-line.mjs';
import {positionPepe} from './silver-checkpoints.mjs';

export function keepPick(ps,cands,logits,best,plan){
  const reject=({act})=>{
    if(act.kind!=='sell')return false;
    const p=ps.find(act.uid)?.piece;
    if(!chess(p)||!plan.keep.includes(name(ps,p)))return false;
    return !own(ps).some(q=>q.uid!==p.uid&&name(ps,q)===name(ps,p));
  };
  if(!reject(cands[best]))return best;
  return cands.map((_,i)=>i).sort((i,j)=>logits[j]-logits[i]).find(i=>!reject(cands[i]))??best;
}
export function supportStep(when,r,ps,rec,plan){
  if(when==='after'){
    if(plan.center)positionPepe(r,ps,rec);
    if(plan.aim)aimPallas(ps,rec.moves);
    return;
  }
  const protectedNames=[...plan.keep,'霍尔海雅','华法琳','帕拉斯','空弦'];
  for(const unit of plan.keep){
    if(ops(ps).some(p=>name(ps,p)===unit))continue;
    const p=ps.hand.find(q=>chess(q)&&name(ps,q)===unit);
    if(!p)continue;
    const cost=q=>q.items.length*10+Number(ps.gd.isGolden(q.id))*6+ps.gd.chess(q.id).tier;
    const q=ops(ps).filter(q=>!protectedNames.includes(name(ps,q))&&ps._legal(p,...loc(ps,q).split(',').map(Number)))
      .sort((a,b)=>cost(a)-cost(b))[0];
    if(q)move(ps,p,loc(ps,q),q.dir||'RIGHT',rec.moves);
  }
}
