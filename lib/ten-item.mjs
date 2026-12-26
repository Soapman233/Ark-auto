import {pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {quartet,own,name} from './silver-line.mjs';

const routes={
  助力:{id:'deputShip',priority:['迷迭香','帕拉斯','罗比菈塔','安哲拉']},
  聚合:{id:'docShip',priority:['纯烬艾雅法拉','遥','风絮','流明','夜莺']},
  萨尔贡:{id:'sargonShip',priority:['鸿雪','佩佩','森蚺','泡泡']}
};
const core=new Set([...quartet,...Object.values(routes).flatMap(t=>t.priority),
  '华法琳','薇薇安娜','淬羽赫默','异客','隐德来希','逻各斯','霍尔海雅']);

export function itemPick(state,plan,r,ps,cands,logits,best,rec){
  const route=routes[state?.target],old=cands[best]?.act;
  if(!route||plan!=='item'||r<8||r>14||rec.tenItem||old?.kind!=='equip')return best;
  const item=(ps.itemCards?.()??ps.hand).find(p=>p?.kind==='item'&&p.uid===old.item);
  const label=item&&ps.gd.item(item.id)?.name;
  const mimic=label==='拟态物质',project=label==='博士投影';
  if(!mimic&&!project&&!['随身身份牌','卫戍推荐信'].includes(label))return best;
  const pieces=own(ps),before=pieces.find(p=>p.uid===old.target);
  if(!before||core.has(name(ps,before)))return best;
  const bonds=p=>pieceBonds(ps.gd,p,ps.m?.rules);
  const ordinary=p=>!ps.gd.isGolden(p.id);
  const copies=p=>pieces.filter(q=>q.id===p.id&&ordinary(q));
  const pending=p=>p.items?.some(it=>ps.gd.item(it.id)?.name==='博士投影');
  const active=p=>bonds(p).filter(id=>ps.bonds[id]?.active&&!ps.gd.bond(id)?.noStack);
  // Preserve a guaranteed merge and any already useful allocation of layers.
  if(mimic&&copies(before).length>=2)return best;
  if(!mimic&&!project&&(!ps.bonds[route.id]?.active||bonds(before).includes(route.id)))return best;
  const field=new Map([...ps.board.values()].filter(p=>p?.kind==='chess').map(p=>[p.uid,p]));
  const choices=[];
  for(const [i,{act}] of cands.entries()){
    if(act.kind!=='equip'||act.item!==old.item||act.target===old.target)continue;
    const p=field.get(act.target);
    if(!p||!bonds(p).includes(route.id))continue;
    const to=name(ps,p),rank=route.priority.indexOf(to);
    if(mimic||project){
      if(rank<0||!ordinary(p))continue;
      const same=copies(p);
      if(same.some(pending)||same.length!==(mimic?2:1))continue;
      // 助力 upper tiers count normal and elite forms separately.
      if(route.id==='deputShip'&&pieces.some(q=>!ordinary(q)&&name(ps,q)===to))continue;
    }else if(active(p).length<Math.max(2,active(before).length))continue;
    choices.push({i,to,rank:rank<0?99:rank,count:active(p).length});
  }
  const pick=choices.sort((a,b)=>(mimic||project?a.rank-b.rank:b.count-a.count)||
    a.rank-b.rank||logits[b.i]-logits[a.i])[0];
  if(!pick)return best;
  rec.tenItem={round:r,item:label,from:name(ps,before),to:pick.to};
  return pick.i;
}
