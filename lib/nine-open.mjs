// R6 public shop and owned pieces only. Try filling an uncommon core with
// distinct operators, without reserving future rolls or using the seed.
import {pieceBonds,computeBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {chess,name,own,ops,loc,move,quartet} from './silver-line.mjs';

const routes={
  伊比利亚:['iberiaShip','棘刺','引星棘刺','流明','旅骨','深靛'],
  炎:['yanShip','夕','风絮','烛煌','黍','仇白'],
  维多利亚:['victoriaShip','维娜·维多利亚','涤火杰西卡','烛煌','Miss.Christine','慕斯'],
  谢拉格:['kjeragShip','圣聆初雪','初雪','锏','雪猎','哈洛德'],
  萨尔贡:['sargonShip','鸿雪','佩佩','森蚺','泡泡','艾丝黛尔'],
  叙拉古:['siracusaShip','荒芜拉普兰德','安洁莉娜','伺夜','复奏','忍冬','拉普兰德'],
  乌萨斯:['ursusShip','冻河','塔露拉','乌啾','赫拉格','折桠','烈夏']
};
const keys=Object.keys(routes);
export const openFeatures=['life','shop','funds','upgrade','empty','owned','deployed','seen',
  'sources','newSource','layer','other','leithania','elite','court','active','offer',...keys];
const has=(ps,p,id)=>chess(p)&&pieceBonds(ps.gd,p,ps.m.rules).includes(id);
const names=(ps,pset)=>new Set(pset.map(p=>name(ps,p)));
const sources=(ps,t,p)=>routes[t].slice(1).includes(name(ps,p));
const top=(ps,except)=>Math.max(0,...Object.entries(ps.bonds)
  .filter(([id,b])=>b.active&&id!==except&&!ps.gd.bond(id)?.noStack).map(([,b])=>b.layers));
const fullCourt=(ps,units)=>{
  const held=names(ps,units);
  return quartet.filter(n=>held.has(n)).length;
};
const visible=p=>chess(p)&&!p.sold;
export function openState(m,ps){
  if(m.round!==6||ps.lp<10)return null;
  const field=ops(ps),units=own(ps),parts=fullCourt(ps,units);
  const leith=ps.bonds.lethaniaShip;
  if(parts>=3||leith?.active&&leith.layers>=35)return null;
  const offers=(ps.offers?.[0]?.slots??[]).filter(visible);
  const slots=[...ps.shop.slots.filter(visible),...offers];
  let best=-Infinity,state=null;
  for(const t of keys){
    const [id]=routes[t],bond=ps.bonds[id];
    if(!bond||!m.bondPlayable(id))continue;
    const members=units.filter(p=>has(ps,p,id)),held=names(ps,members);
    if(!held.size||held.size>=3)continue;
    const next=slots.filter(p=>has(ps,p,id)&&!held.has(name(ps,p)));
    const seen=names(ps,next).size,src=names(ps,members.filter(p=>sources(ps,t,p))).size;
    if(held.size===1&&!seen)continue;
    const on=names(ps,field.filter(p=>has(ps,p,id))).size;
    const gain=+next.some(p=>sources(ps,t,p)),offer=+next.some(p=>offers.includes(p));
    const score=8*+(held.size+seen>=3)+3*held.size+on+src+gain+offer+0.5*seen;
    if(score<=best)continue;
    const x=[ps.lp,ps.shop.level,ps.funds,ps.shop.upgradePrice??0,ps.hand.filter(p=>!p).length,
      held.size,on,seen,src,gain,bond.layers,top(ps,id),leith?.active?leith.layers:0,
      field.filter(p=>ps.gd.isGolden(p.id)).length,parts,+bond.active,offer,...keys.map(k=>+(k===t))];
    if(x.length!==openFeatures.length||!x.every(Number.isFinite))throw Error('早期转阵数据不完整');
    best=score;state={target:t,round:6,x};
  }
  return state;
}

function eligible(state,plan,r,ps){
  if(!state||!['early','commit'].includes(plan)||r<6||r>12||ps.lp<9)return false;
  const id=routes[state.target][0],b=ps.bonds[id],leith=ps.bonds.lethaniaShip;
  if(!ps.m.bondPlayable(id)||!b||b.layers>500||leith?.active&&leith.layers>=100)return false;
  if(b.active&&plan==='early')return false;
  if(!b.active&&(r>10||top(ps,id)>=200))return false;
  return fullCourt(ps,own(ps))<3;
}
const slot=(ps,a)=>a.kind==='offer'?ps.offers?.[0]?.slots[a.idx]:a.kind==='buy'?ps.shop.slots[a.idx]:null;
function affordable(ps,p){
  const reserve=ps.shop.level<4?Math.max(0,ps.shop.upgradePrice??0):2;
  return visible(p)&&ps.hand.filter(h=>!h).length>=2&&ps.funds-ps.priceOf(p)>=reserve;
}
export function openPick(state,plan,r,ps,cands,logits,best,rec){
  const act=cands[best].act;
  if(act.kind==='level'||rec.openBuy||!eligible(state,plan,r,ps))return best;
  const t=state.target,[id]=routes[t];
  const field=own(ps).filter(p=>has(ps,p,id)),held=names(ps,field);
  if(!held.size)return best;
  const ready=held.size>=3||ps.bonds[id].active;
  const old=slot(ps,act);
  if(visible(old)&&(ps.completesChessMerge(old.id)||quartet.includes(name(ps,old))||
    has(ps,old,id)&&!held.has(name(ps,old))))return best;
  let choice=best,priority=-Infinity;
  if(!ready||plan==='commit'&&!field.some(p=>routes[t].slice(1,4).includes(name(ps,p)))){
    for(let i=0;i<cands.length;i++){
      const a=cands[i].act,p=slot(ps,a);
      if(!visible(p)||!has(ps,p,id)||held.has(name(ps,p)))continue;
      const generator=sources(ps,t,p);
      if(ready&&!routes[t].slice(1,4).includes(name(ps,p)))continue;
      if(a.kind==='buy'){
        if(act.kind==='offer'||!affordable(ps,p))continue;
        if(held.size===1&&!generator&&r>8)continue;
      }
      const score=logits[i]+(generator?4:0);
      if(score>priority){priority=score;choice=i;}
    }
  }
  if(choice!==best){
    const a=cands[choice].act;
    rec.openBuy=[t,name(ps,slot(ps,a)),act.kind,a.kind];
    return choice;
  }
  if(plan!=='commit'||rec.openKeep||!['bench','sell'].includes(act.kind))return best;
  const p=ps.find(act.uid)?.piece;
  if(!has(ps,p,id)||field.some(q=>q!==p&&name(ps,q)===name(ps,p)))return best;
  if(held.size>3&&!sources(ps,t,p))return best;
  const keep=cands.map((_,i)=>i).filter(i=>{
    const a=cands[i].act;
    return ['end','level','offer'].includes(a.kind)||a.kind==='buy'&&affordable(ps,slot(ps,a));
  })
    .sort((a,b)=>logits[b]-logits[a])[0];
  if(keep===undefined)return best;
  rec.openKeep=[t,name(ps,p),act.kind,cands[keep].act.kind];
  return keep;
}

const protect=new Set([...quartet,'纯烬艾雅法拉','黑键','棘刺','溯光星源','隐德来希','帕拉斯','迷迭香','霍尔海雅']);
export function openLayout(state,plan,when,r,ps,rec){
  if(when!=='before'||!eligible(state,plan,r,ps))return;
  const t=state.target,[id]=routes[t],board=ops(ps);
  const present=names(ps,board.filter(p=>has(ps,p,id)));
  const candidates=ps.hand.filter(p=>has(ps,p,id)&&!present.has(name(ps,p))&&
    (!ps.bonds[id].active||sources(ps,t,p)))
    .sort((a,b)=>Number(sources(ps,t,b))-Number(sources(ps,t,a)));
  if(!candidates.length)return;
  const protectedBonds=Object.entries(ps.bonds).filter(([k,b])=>b.active&&
    (ps.gd.bond(k).isCore||b.layers>=35)&&!ps.gd.bond(k).noStack);
  const out=board.filter(p=>!ps.gd.isGolden(p.id)&&!p.items?.length&&!has(ps,p,id)&&
    !protect.has(name(ps,p))&&ps.gd.chess(p.id).tier<=4)
    .sort((a,b)=>ps.gd.chess(a.id).tier-ps.gd.chess(b.id).tier);
  for(const p of candidates)for(const q of out){
    const key=loc(ps,q);
    if(!ps._legal(p,...key.split(',').map(Number)))continue;
    const after=computeBonds(ps.gd,{board:new Map(ps.board).set(key,p),
      hand:ps.hand.map(u=>u===p?q:u),layers:ps.layers,bondCountBonus:ps.bondCountBonus,m:ps.m});
    if(!after[id]?.active||protectedBonds.some(([k,b])=>!after[k]?.active||after[k].tier<b.tier))continue;
    move(ps,p,key,q.dir||'RIGHT',rec.moves);
    rec.openDeploy=[t,name(ps,p),name(ps,q)];
    return;
  }
}
