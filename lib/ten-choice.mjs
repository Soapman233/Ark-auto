import {rankScore} from './bond-ranker.mjs';
import {ops,own,name} from './silver-line.mjs';
export const sources={
  聚合:['纯烬艾雅法拉','遥','风絮','流明','夜莺'],
  助力:['迷迭香','帕拉斯','罗比菈塔','安哲拉'],
  萨尔贡:['鸿雪','佩佩','森蚺','泡泡']
};
export const names=Object.keys(sources);
export const ids={聚合:'docShip',助力:'deputShip',萨尔贡:'sargonShip'};
export const plans=['buy','level','item','focus','field'];
export const later=['delay','rush'];
export const trainable=[...plans,...later];
export const features=['round','life','shop','funds','cost','empty','layers','lead','gain','members',
 'sourceCount','goldenSources','key','goldenKey','helper','copies','projected','cardMerge','gap',...names];
export function signal(r,m,ps,t,detail={}){
  const n=ids[t],b=ps.bonds[n],ownList=own(ps),field=ops(ps),src=sources[t];
  const has=(p,i=src.length)=>src.slice(0,i).includes(name(ps,p));
  const gold=p=>ps.gd.isGolden(p.id);
  const high=Math.max(0,...Object.entries(ps.bonds).filter(([id,b])=>b.active&&id!==n&&!ps.gd.bond(id).noStack).map(([,v])=>v.layers));
  const last=m.arkLastRound;
  const gain=(last?.bonds[t]??0)-(last?.before?.bonds[t]??0);
  const companion={聚合:['薇薇安娜','华法琳','阿米娅','Mon3tr'],助力:['帕拉斯','淬羽赫默','塞雷娅'],萨尔贡:['异客','佩佩','华法琳']}[t];
  const x=[r,ps.lp,ps.shop.level,ps.funds,ps.shop.upgradePrice??0,ps.hand.filter(p=>!p).length,b.layers,high,gain,b.count,
    field.filter(p=>has(p)).length,field.filter(p=>has(p)&&gold(p)).length,
    +field.some(p=>has(p,1)),+field.some(p=>has(p,1)&&gold(p)),
    field.filter(p=>companion.includes(name(ps,p))).length,ownList.filter(p=>has(p,1)).length,
    b.layers+(16-r)*gain,+!!detail.merge,detail.gap??0,...names.map(k=>+(t===k))];
  if(x.length!==features.length||!x.every(Number.isFinite))throw Error('第十轮特征无效');
  return {target:t,round:r,x};
}
export function candidates(m,ps,formation=false){
  const held=own(ps).map(p=>name(ps,p));
  return names.filter(t=>{
    const b=ps.bonds[ids[t]];
    if(!b||b.layers>500||!m.bondPlayable(ids[t]))return false;
    const key=held.includes(sources[t][0]);
    return formation?b.active&&(key||b.layers>=40&&held.some(n=>sources[t].includes(n))):
      key||b.active&&b.layers>=10;
  }).sort((a,b)=>{
    const v=t=>ps.bonds[ids[t]].layers+40*Number(held.includes(sources[t][0]));
    return v(b)-v(a);
  });
}
export function decide10(model,p,state){
  if(p==='protect')return model.protect;
  const policy=model.policy[p];
  if(!policy)return false;
  const {limit,rule}=policy,x=state.x;
  if(rule==='key'&&!x[12]||rule==='combo'&&(!x[12]||!x[14])||
    rule==='lead'&&x[6]+40<x[7]||rule==='safe'&&x[1]<15)return false;
  return rankScore(model.nets[p],x)>limit;
}
export function firstChoice(model,events){
  return Object.entries(events).find(([p,e])=>decide10(model,p,e.state))?.[0]??null;
}