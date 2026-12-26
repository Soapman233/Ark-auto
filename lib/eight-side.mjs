// Choose from the completed R10 snapshot. Never infer a missing bond from
// a future draw. A drawn secondary can still be active through another core.
import {getVersionData} from '../.runtime/engine/server/data.js';
import {computeBonds,pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {DIRS,frontOf} from '../.runtime/engine/server/sim/dir.js';
import {version} from './study.mjs';
import {stackGoal} from '../web/bond-levels.js';
import {chess,ops,loc,move,name} from './silver-line.mjs';

export const sideFeatures=['layers','life','shop','gain','otherPeak','otherGain','rare','sargon','deputy',
  'doc','precision','arts','skill','leithania','listed','sources','goldSources','directional','shared',
  'otherHigh','lifeLost','elite','spread','projected'];
const floors=[['萨尔贡',60],['助力',100],['聚合',120]];
const sources={
  萨尔贡:['鸿雪','佩佩','森蚺','泡泡','艾丝黛尔'],
  助力:['迷迭香','帕拉斯','罗比菈塔','安哲拉'],
  聚合:['纯烬艾雅法拉','风絮','遥','流明','夜莺'],
  精准:['迷迭香','鸿雪','霍尔海雅','空弦','旅骨','折光'],
  奥术:['溯光星源','棘刺','霍尔海雅','夕','卡达'],
  灵巧:['隐德来希','帕拉斯','佩佩','云迹','卡达'],
  莱塔尼亚:['纯烬艾雅法拉','黑键','锏','折光','地灵'],
};
const grantors=['帕拉斯','空弦','旅骨','渡桥','青枳'];
let bonds,members;
function spec(n){
  if(!bonds){
    const data=getVersionData(version);
    bonds=new Map(Object.values(data.bonds).map(b=>[b.name,b]));
    members=new Map(Object.values(data.chess).filter(c=>!c.isGolden).map(c=>[c.name,c.bonds]));
  }
  return bonds.get(n);
}
export function sideFromRow(row,bans=[],playable=null){
  if(row?.round!==10||row.hp<7)return null;
  const cap=stackGoal.highAbove;
  const list=Object.entries(row.bonds).filter(([n,l])=>{
    const b=spec(n);
    return l>0&&b&&!b.noStack&&(playable?playable(b.bondId):!(b.isCore&&bans.includes(n)));
  }).sort((a,b)=>b[1]-a[1]||spec(a[0]).identifier-spec(b[0]).identifier);
  const rare=floors.find(([n,min])=>list.some(([key,l])=>key===n&&l>=min&&l<=cap));
  const second=list.slice(1).find(([n,l])=>l>=140&&l<=cap&&sources[n]);
  if(!rare&&!second)return null;
  const target=(rare??second)[0],layers=row.bonds[target];
  const [primary,other]=list.find(([n])=>n!==target)??[null,0];
  const gain=layers-(row.before.bonds[target]??layers);
  const listSource=sources[target],units=row.units.map(n=>n.replace(/^★/,''));
  const shared=units.filter(n=>primary&&[target,primary].every(k=>members.get(n)?.includes(spec(k).bondId)));
  const x=[layers,row.hp,row.shop,gain,other,other-(row.before.bonds[primary]??other),+!!rare,
    ...['萨尔贡','助力','聚合','精准','奥术','灵巧','莱塔尼亚'].map(n=>+(target===n)),+bans.includes(target),
    units.filter(n=>listSource.includes(n)).length,
    row.units.filter((n,i)=>n.startsWith('★')&&listSource.includes(units[i])).length,
    units.filter(n=>grantors.includes(n)).length,shared.length,+!!(other>cap),row.before.hp-row.hp,
    row.units.filter(n=>n.startsWith('★')).length,other-layers,layers+5*gain-cap];
  if(x.length!==sideFeatures.length||!x.every(Number.isFinite))throw Error('第 10 回合盟约数据不完整');
  return {round:11,x,target,rare:!!rare,primary};
}
export function sideState(m,ps){
  if(m.round!==11)return null;
  return sideFromRow(m.arkLastRound,m.disabledBonds.map(id=>ps.gd.bond(id).name),id=>m.bondPlayable(id));
}
function ready(state,plan,r,ps){
  if(!state||!['feed','pair'].includes(plan)||r<11||r>15||ps.lp<7)return false;
  const id=spec(state.target).bondId;
  return ps.bonds[id]?.active&&ps.bonds[id].layers<=stackGoal.highAbove&&ps.m.bondPlayable(id);
}
export function sidePick(state,plan,r,ps,cands,logits,best,rec){
  if(!ready(state,plan,r,ps))return best;
  const act=cands[best].act;
  if(!['bench','sell'].includes(act.kind)||rec.sideKeep)return best;
  const p=ps.find(act.uid)?.piece;
  if(!chess(p))return best;
  const field=ops(ps),n=name(ps,p);
  if(!field.includes(p)||field.some(q=>q!==p&&name(ps,q)===n))return best;
  if(![...sources[state.target].slice(0,3),'帕拉斯'].includes(n))return best;
  // Keep the last deployed source at most once per round and never sell a
  // different member or break the reference policy's hand reserve.
  const i=cands.map((_,i)=>i).filter(i=>!['bench','sell'].includes(cands[i].act.kind))
    .sort((a,b)=>logits[b]-logits[a])[0];
  if(i===undefined)return best;
  rec.sideKeep=[n,act.kind,cands[i].act.kind];
  return i;
}
const carries=(ps,p,n)=>!!n&&chess(p)&&pieceBonds(ps.gd,p,ps.m.rules).includes(spec(n).bondId);
function deploy(state,ps,rec){
  const {target,primary}=state,field=ops(ps);
  const keep=new Set([...sources[target],...(sources[primary]??[]),...grantors,
    '华法琳','霍尔海雅','迷迭香','隐德来希','纯烬艾雅法拉','薇薇安娜','佩佩','异客']);
  const wanted=[...new Set([...sources[target].slice(0,3),'帕拉斯'])];
  const choices=ps.hand.filter(chess).filter(p=>wanted.includes(name(ps,p))&&
    !field.some(q=>name(ps,q)===name(ps,p)));
  const priority=p=>Number(carries(ps,p,primary))*10-wanted.indexOf(name(ps,p));
  const weakest=field.filter(q=>!ps.gd.isGolden(q.id)&&!q.items?.length&&!keep.has(name(ps,q))&&
    !carries(ps,q,primary)&&!carries(ps,q,target)).sort((a,b)=>ps.gd.chess(a.id).tier-ps.gd.chess(b.id).tier);
  if(!choices.length||!weakest.length)return;
  const established=Object.entries(ps.bonds).filter(([id,b])=>b.active&&b.layers>=60&&!ps.gd.bond(id).noStack);
  for(const p of choices.sort((a,b)=>priority(b)-priority(a)))for(const q of weakest){
    const key=loc(ps,q);
    if(!ps._legal(p,...key.split(',').map(Number)))continue;
    const after=computeBonds(ps.gd,{board:new Map(ps.board).set(key,p),hand:ps.hand.map(v=>v===p?q:v),
      layers:ps.layers,bondCountBonus:ps.bondCountBonus,m:ps.m});
    if(established.some(([id,b])=>!after[id]?.active||after[id].tier<b.tier))continue;
    move(ps,p,key,q.dir||'RIGHT',rec.moves);
    return;
  }
}
function align(state,plan,r,ps,rec){
  const {primary,target}=state,field=ops(ps);
  for(const p of field){
    const n=name(ps,p);
    if(!grantors.includes(n)||(r===15&&['空弦','青枳'].includes(n)))continue;
    const here=loc(ps,p),[row,col]=here.split(',').map(Number),sign=n==='青枳'?-1:1;
    const current=ps.board.get(frontOf(row,col,p.dir||'RIGHT',sign).join(','));
    const already=carries(ps,current,target),protect=carries(ps,current,primary);
    if(already&&(plan==='feed'||protect))continue;
    const options=[];
    for(const q of field){
      if(p===q||!carries(ps,q,target))continue;
      const dual=carries(ps,q,primary);
      // Don't steal an existing grant from the other high candidate.
      if(!dual&&(already||protect))continue;
      const [tr,tc]=loc(ps,q).split(',').map(Number);
      for(const dir of DIRS){
        const [a,b]=frontOf(tr,tc,dir,-sign),key=a+','+b;
        const dist=Math.abs(a-row)+Math.abs(b-col);
        if(dist>(plan==='pair'&&n==='帕拉斯'?3:1))continue;
        if((ps.board.has(key)&&ps.board.get(key)!==p)||!ps._legal(p,a,b))continue;
        if(here===key&&!ps._roomForOutOfRange(p,key,dir))continue;
        const cost=4*dist+Number(p.dir!==dir)-(dual?16:0);
        options.push({key,dir,cost});
      }
    }
    const pick=options.sort((a,b)=>a.cost-b.cost)[0];
    if(pick)move(ps,p,pick.key,pick.dir,rec.moves);
  }
}
export function sideLayout(state,plan,when,r,ps,rec){
  if(!ready(state,plan,r,ps))return;
  if(when==='before'&&plan==='pair'&&ps.lp>=12&&r<=13)deploy(state,ps,rec);
  if(when==='after')align(state,plan,r,ps,rec);
}
