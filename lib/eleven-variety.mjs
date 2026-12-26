import {pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {DIRS,frontOf} from '../.runtime/engine/server/sim/dir.js';
import {chess,name,ops,loc,move,quartet} from './silver-line.mjs';

// Only score recurring sources of the named bond. Affiliation alone does
// not imply that a unit generates layers, particularly for secondary bonds.
const sources={
  聚合:['纯烬艾雅法拉','遥','风絮'],
  莱塔尼亚:['纯烬艾雅法拉','黑键','折光','锏','地灵'],
  奥术:['溯光星源','棘刺','夕','霍尔海雅','卡达'],
  迅捷:['引星棘刺','冻河','妮芙','焰尾'],
  伊比利亚:['引星棘刺','棘刺','旅骨','深靛'],
  谢拉格:['圣聆初雪','初雪','锏'],
  叙拉古:['荒芜拉普兰德','伺夜','复奏'],
  炎:['夕','风絮','烛煌'],
  奇迹:['遥','云迹','维娜·维多利亚']
};
const routes=Object.keys(sources);
const grants=['帕拉斯','空弦','旅骨','青枳','渡桥'];
export const varietyFeatures=['round','life','funds','shop','layers','lastCombat','other','lead',
  'members','sources','eliteSources','grants','viviana','shared','isBuy','isLetter','isSource',
  'isMerge','gap','listed',...routes];

const active=(ps,p)=>chess(p)?pieceBonds(ps.gd,p,ps.m?.rules)
  .filter(id=>ps.bonds[id]?.active&&!ps.gd.bond(id).noStack):[];

export function variety(r,m,ps,cands,logits,best){
  if(r<8||r>14||ps.lp<10)return null;
  const prior=cands[best].act;
  const equip=prior.kind==='equip';
  if(!equip&&(r>12||ps.lp<13||!['refresh','end'].includes(prior.kind)))return null;
  let label,old;
  if(equip){
    const item=(ps.itemCards?.()??ps.hand).find(q=>q?.kind==='item'&&q.uid===prior.item);
    label=item&&ps.gd.item(item.id)?.name;
    if(!['随身身份牌','卫戍推荐信'].includes(label))return null;
    old=ps.find(prior.target)?.piece;
    if(!chess(old)||quartet.includes(name(ps,old)))return null;
  }
  const lines=Object.entries(ps.bonds).filter(([id,b])=>b.active&&!ps.gd.bond(id).noStack);
  const ready=lines.filter(([id,b])=>sources[ps.gd.bond(id).name]&&b.layers>=25&&b.layers<=500&&m.bondPlayable(id));
  if(!ready.length)return null;
  const field=ops(ps),units=field.map(p=>name(ps,p)),oldBonds=active(ps,old);
  let choice;
  for(const [i,{act}] of cands.entries()){
    if(i===best)continue;
    let p,merge=false;
    if(equip){
      if(act.kind!=='equip'||act.item!==prior.item)continue;
      p=field.find(q=>q.uid===act.target);
      if(!p)continue;
    }else{
      if(act.kind!=='buy')continue;
      p=ps.shop.slots[act.idx];
      if(!chess(p)||p.sold||ps.priceOf(p)>ps.funds)continue;
      merge=ps.completesChessMerge(p.id);
      if(!merge&&(ps.hand.filter(q=>!q).length<2||ps.funds-ps.priceOf(p)<3||
        units.includes(name(ps,p))||ps.hand.some(q=>chess(q)&&name(ps,q)===name(ps,p))))continue;
    }
    const ids=active(ps,p),card=name(ps,p);
    // A transfer must preserve every established line the original item fed.
    if(equip&&(ids.length<Math.max(2,oldBonds.length)||
      oldBonds.some(k=>ps.bonds[k].layers>=140&&!ids.includes(k))))continue;
    for(const [id,b] of ready){
      if(!ids.includes(id)||oldBonds.includes(id))continue;
      const target=ps.gd.bond(id).name,list=sources[target],source=list.includes(card);
      if(!equip&&(!source||!merge&&list.indexOf(card)>1))continue;
      const value=b.layers+30*Number(source)+40*Number(merge)+15*ids.length;
      if(!choice||value>choice.value||value===choice.value&&logits[i]>logits[choice.i])
        choice={i,target,id,b,list,source,merge,value,card,shared:ids.length};
    }
  }
  if(!choice)return null;
  const {i,target,id,b,list,source,merge,card,shared}=choice;
  const other=Math.max(0,...lines.filter(([k])=>k!==id).map(([,v])=>v.layers));
  const last=m.arkLastRound;
  const gain=(last?.bonds?.[target]??0)-(last?.before?.bonds?.[target]??0);
  const x=[r,ps.lp,ps.funds,ps.shop.level,b.layers,gain,other,b.layers-other,b.count,
    units.filter(n=>list.includes(n)).length,field.filter((p,j)=>list.includes(units[j])&&ps.gd.isGolden(p.id)).length,
    units.filter(n=>grants.includes(n)).length,+units.includes('薇薇安娜'),shared,+!equip,
    +(label==='卫戍推荐信'),+source,+merge,Math.max(-10,Math.min(10,logits[best]-logits[i])),
    +!!m.disabledBonds?.includes(id),...routes.map(n=>+(n===target))];
  if(x.length!==varietyFeatures.length||!x.every(Number.isFinite))throw Error('盟约分支特征无效');
  return {target,i,x,detail:{round:r,from:equip?name(ps,old):prior.kind,to:card,item:label??null,merge}};
}

// Rotate at most one grantor after deployment. A move may not take a
// recurring grant away from another active bond or displace a recipient.
export function varietyLayout(when,r,m,ps,rec,target){
  if(when!=='after'||r<8||r>15||ps.lp<10||!sources[target])return;
  const id=Object.keys(ps.bonds).find(k=>ps.gd.bond(k).name===target);
  if(!id||!ps.bonds[id].active||ps.bonds[id].layers>500||!m.bondPlayable(id))return;
  const field=ops(ps);
  if(quartet.every(n=>field.some(p=>name(ps,p)===n)))return;
  for(const p of field){
    const n=name(ps,p);
    if(!grants.includes(n)||r===15&&['空弦','青枳'].includes(n))continue;
    const key=loc(ps,p),[a,b]=key.split(',').map(Number);
    const facing=d=>active(ps,ps.board.get(frontOf(a,b,d,n==='青枳'?-1:1).join(',')));
    const old=facing(p.dir||'RIGHT');
    if(old.includes(id)||!ps._legal(p,a,b))continue;
    const next=DIRS.find(d=>{
      const to=facing(d);
      return to.includes(id)&&old.every(k=>to.includes(k))&&ps._roomForOutOfRange(p,key,d);
    });
    if(next){move(ps,p,key,next,rec.moves);return;}
  }
}
