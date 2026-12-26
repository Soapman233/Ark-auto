// Pursue a rare core until settlement. Evaluate all required swaps together
// so an otherwise useless one-piece substitution is never made on its own.
import {pieceBonds,computeBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {chess,name,own,ops,loc,move,quartet} from './silver-line.mjs';

const sources={
  萨尔贡:['鸿雪','佩佩','森蚺','泡泡','艾丝黛尔'],
  伊比利亚:['棘刺','引星棘刺','流明','旅骨','深靛'],
  炎:['夕','风絮','烛煌','黍','仇白'],
  维多利亚:['维娜·维多利亚','涤火杰西卡','烛煌','Miss.Christine','慕斯'],
  谢拉格:['圣聆初雪','初雪','锏','雪猎','哈洛德'],
  叙拉古:['荒芜拉普兰德','安洁莉娜','伺夜','复奏','忍冬','拉普兰德'],
  乌萨斯:['冻河','塔露拉','乌啾','赫拉格','折桠','烈夏']
};
const carries=(ps,p,id)=>chess(p)&&pieceBonds(ps.gd,p,ps.m.rules).includes(id);
function active(s,plan,r,ps){
  if(!s||plan!=='core'||r<6||r>15||ps.lp<7||!sources[s.target])return;
  const id=ps.gd.bondIds.find(k=>ps.gd.bond(k).name===s.target);
  if(!id||!ps.m.bondPlayable(id))return;
  return id;
}
const slot=(ps,a)=>a.kind==='offer'?ps.offers?.[0]?.slots[a.idx]:a.kind==='buy'?ps.shop.slots[a.idx]:null;
const names=(ps,units)=>new Set(units.map(p=>name(ps,p)));
export function corePick(s,plan,r,ps,cands,logits,best,rec){
  const act=cands[best].act;
  if(act.kind==='level')return best;
  const id=active(s,plan,r,ps);
  if(!id)return best;
  const units=own(ps).filter(p=>carries(ps,p,id)),held=names(ps,units);
  if(!held.size)return best;
  const src=sources[s.target];
  const old=slot(ps,act);
  if(chess(old)&&(ps.completesChessMerge(old.id)||quartet.includes(name(ps,old))||
    carries(ps,old,id)&&!held.has(name(ps,old))))return best;
  if((rec.coreBuys?.length??0)<2&&r<=13&&
    (held.size<3||!src.slice(0,3).some(n=>held.has(n)))){
    let choice=best,score=-Infinity;
    for(let i=0;i<cands.length;i++){
      const a=cands[i].act,p=slot(ps,a);
      if(!carries(ps,p,id)||p.sold||held.has(name(ps,p)))continue;
      const pos=src.indexOf(name(ps,p));
      if(held.size>=3&&(pos<0||pos>=3))continue;
      if(a.kind==='buy'){
        const reserve=ps.shop.level<4?Math.max(0,ps.shop.upgradePrice??0):1;
        if(act.kind==='offer'||ps.funds-ps.priceOf(p)<reserve||!ps.hand.some(q=>!q))continue;
      }
      const v=logits[i]+(pos<0?0:6-pos);
      if(v>score){score=v;choice=i;}
    }
    if(choice!==best){
      (rec.coreBuys??=[]).push(name(ps,slot(ps,cands[choice].act)));
      return choice;
    }
  }
  if(!['sell','bench'].includes(act.kind)||(rec.coreKeep?.length??0)>=3)return best;
  const p=ps.find(act.uid)?.piece;
  if(!carries(ps,p,id))return best;
  const field=ops(ps).filter(q=>carries(ps,q,id));
  const relevant=field.includes(p)?field:units,n=name(ps,p);
  if(relevant.some(q=>q!==p&&name(ps,q)===n)||
      names(ps,relevant).size>3&&!src.slice(0,3).includes(n))return best;
  const choice=cands.map((_,i)=>i).filter(i=>{
    const a=cands[i].act;
    if(a.kind==='buy'){
      const p=slot(ps,a),reserve=ps.shop.level<4?Math.max(0,ps.shop.upgradePrice??0):1;
      return p&&!p.sold&&ps.funds-ps.priceOf(p)>=reserve;
    }
    return !['sell','bench','refresh'].includes(a.kind);
  }).sort((a,b)=>logits[b]-logits[a])[0];
  if(choice===undefined)return best;
  (rec.coreKeep??=[]).push([act.kind,n,cands[choice].act.kind]);
  return choice;
}

const protect=new Set([...quartet,'纯烬艾雅法拉','隐德来希','迷迭香','霍尔海雅','帕拉斯','逻各斯']);
export function coreLayout(s,plan,when,r,ps,rec){
  if(when!=='before')return;
  const id=active(s,plan,r,ps);
  if(!id)return;
  const field=ops(ps),on=names(ps,field.filter(p=>carries(ps,p,id)));
  const src=sources[s.target],power=p=>src.slice(0,3).includes(name(ps,p));
  const ready=ps.bonds[id].active;
  if(ready&&field.some(p=>carries(ps,p,id)&&power(p)))return;
  const options=ps.hand.filter(p=>carries(ps,p,id)&&!on.has(name(ps,p))&&(!ready||power(p)))
    .sort((p,q)=>Number(power(q))-Number(power(p)));
  if(!options.length)return;
  const out=field.filter(p=>!carries(ps,p,id)&&!protect.has(name(ps,p))&&!p.items?.length&&
    (!ps.gd.isGolden(p.id)||ps.gd.chess(p.id).tier<=2))
    .sort((a,b)=>ps.gd.chess(a.id).tier-ps.gd.chess(b.id).tier);
  const keep=Object.entries(ps.bonds).filter(([k,b])=>b.active&&!ps.gd.bond(k).noStack&&
    (ps.gd.bond(k).isCore||b.layers>=80));
  const max=Math.min(ready?1:3,Math.floor(field.length/2),out.length,options.length);
  const harmony=Number(!on.size&&!!ps.bonds.maniShip?.active);
  const needed=Math.max(1,3-(ps.bonds[id].count??on.size)-harmony);
  if(!ready&&needed>max)return;
  let attempts=0;
  function search(start,swaps,used){
    if(swaps.length>0&&(ready||swaps.length>=needed)){
      const board=new Map(ps.board),hand=ps.hand.slice();
      for(const {p,q,key} of swaps){
        board.set(key,p);
        hand[hand.indexOf(p)]=q;
      }
      const after=computeBonds(ps.gd,{m:ps.m,board,hand,layers:ps.layers,bondCountBonus:ps.bondCountBonus});
      if(after[id]?.active&&keep.every(([k,b])=>after[k]?.active&&after[k].tier>=b.tier))return swaps;
    }
    if(swaps.length>=max||swaps.length>=needed||attempts>=120)return;
    for(let i=start;i<options.length;i++){
      const p=options[i],n=name(ps,p);
      if(used.has(n))continue;
      for(const q of out){
        if(swaps.some(x=>x.q===q))continue;
        const key=loc(ps,q);
        if(!ps._legal(p,...key.split(',').map(Number)))continue;
        if(++attempts>120)return;
        const result=search(i+1,[...swaps,{p,q,key}],new Set([...used,n]));
        if(result)return result;
      }
    }
  }
  const picked=search(0,[],new Set());
  if(!picked)return;
  for(const {p,q,key} of picked)move(ps,p,key,q.dir||'RIGHT',rec.moves);
  rec.coreDeploy=picked.map(({p,q})=>[name(ps,p),name(ps,q)]);
}
