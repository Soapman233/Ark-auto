// R9 settlement is observable before the R10 shop. All targets refer to
// actually active stackable bonds. A listed secondary may still be playable.
import {getVersionData} from '../.runtime/engine/server/data.js';
import {computeBonds,pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {DIRS,frontOf} from '../.runtime/engine/server/sim/dir.js';
import {chess,name,ops,own,loc,move} from './silver-line.mjs';
import {version} from './study.mjs';

const sources={
  聚合:['纯烬艾雅法拉','遥','风絮','流明','夜莺'],
  助力:['迷迭香','帕拉斯','罗比菈塔','安哲拉'],
  萨尔贡:['鸿雪','佩佩','森蚺'],
  奥术:['棘刺','溯光星源','霍尔海雅','夕','薇薇安娜'],
  莱塔尼亚:['纯烬艾雅法拉','黑键','薇薇安娜','折光','锏']
};
const floor={聚合:62,助力:54,萨尔贡:38,奥术:93,莱塔尼亚:93};
const combat=['纯烬艾雅法拉','遥','黑键','霍尔海雅','佩佩'];
const helpers=['阿米娅','Mon3tr','华法琳','帕拉斯','旅骨','空弦','塞雷娅'];
const protect=new Set([...helpers,...Object.values(sources).flat(),'逻各斯','隐德来希','凛御银灰','艾雅法拉','异客']);
const catalog=new Map(Object.values(getVersionData(version).bonds).map(b=>[b.name,b]));
export const midFeatures=['life','shop','layers','gain','other','otherGain','lead','damage','sources',
  'eliteSources','combat','helpers','pallas','amiya','mon','eyja','viviana','both','listed',...Object.keys(floor)];
export function midFromRow(row,bans=[],playable=null){
  if(row?.round!==9||row.hp<10)return null;
  const raw=row.units,units=raw.map(n=>n.replace(/^★/,''));
  const candidates=Object.keys(floor).filter(n=>{
    const b=catalog.get(n),v=row.bonds[n];
    return v>=floor[n]&&v<=300&&(playable?playable(b.bondId):!(b.isCore&&bans.includes(n)));
  });
  // Run the rare pairings when available. Between Arts and Leithanien
  // favor the more developed line and use source presence for close calls.
  const priority=n=>row.bonds[n]+(floor[n]<90?80:0)+15*units.filter(u=>sources[n].includes(u)).length;
  const target=candidates.sort((a,b)=>priority(b)-priority(a))[0];
  if(!target)return null;
  const [primary,other]=Object.entries(row.bonds).filter(([n])=>n!==target&&!catalog.get(n)?.noStack)
    .sort((a,b)=>b[1]-a[1])[0]??[null,0];
  const list=sources[target],has=n=>+units.includes(n),layers=row.bonds[target];
  const x=[row.hp,row.shop,layers,layers-(row.before.bonds[target]??layers),other,
    other-(row.before.bonds[primary]??other),layers-other,row.before.hp-row.hp,
    units.filter(n=>list.includes(n)).length,units.filter((n,i)=>list.includes(n)&&raw[i].startsWith('★')).length,
    units.filter(n=>combat.includes(n)&&list.includes(n)).length,units.filter(n=>helpers.includes(n)).length,
    ...['帕拉斯','阿米娅','Mon3tr','纯烬艾雅法拉','薇薇安娜'].map(has),
    +!!(row.bonds.莱塔尼亚&&row.bonds.聚合),+bans.includes(target),...Object.keys(floor).map(n=>+(n===target))];
  if(x.length!==midFeatures.length||!x.every(Number.isFinite))throw Error('R9 特征无效');
  return {target,round:10,primary,x};
}
export const midState=(m,ps)=>midFromRow(m.arkLastRound,m.disabledBonds.map(id=>ps.gd.bond(id).name),id=>m.bondPlayable(id));
const id=n=>catalog.get(n)?.bondId;
const carries=(ps,p,n)=>chess(p)&&!!n&&pieceBonds(ps.gd,p,ps.m.rules).includes(id(n));
function ready(s,r,ps){
  const b=ps.bonds[id(s.target)];
  return r>=10&&r<=15&&ps.lp>=8&&b?.active&&b.layers<=500&&ps.m.bondPlayable(id(s.target));
}
export function midPick(s,plan,r,ps,cands,logits,best,rec){
  if(!ready(s,r,ps)||rec.ninePick)return best;
  const act=cands[best].act,priority=sources[s.target].slice(0,3),field=ops(ps);
  if(['bench','sell'].includes(act.kind)){
    const p=ps.find(act.uid)?.piece;
    if(chess(p)&&field.includes(p)&&priority.includes(name(ps,p))&&
      !field.some(q=>q!==p&&name(ps,q)===name(ps,p))){
      const i=cands.map((_,i)=>i).filter(i=>!['sell','bench'].includes(cands[i].act.kind))
        .sort((a,b)=>logits[b]-logits[a])[0];
      if(i!==undefined){rec.ninePick=['keep',name(ps,p)];return i;}
    }
  }
  if(plan!=='engine'||r>12||ps.lp<13||!['end','refresh','buy','offer'].includes(act.kind))return best;
  const stock=a=>a.kind==='offer'?ps.offers?.[0]?.slots[a.idx]:a.kind==='buy'?ps.shop.slots[a.idx]:null;
  const orig=stock(act);
  if(chess(orig)&&protect.has(name(ps,orig)))return best;
  const held=new Set(own(ps).map(p=>name(ps,p)));
  for(const n of priority){
    if(held.has(n))continue;
    const i=cands.findIndex(({act:a})=>{
      const p=stock(a);
      if(!chess(p)||p.sold||name(ps,p)!==n)return false;
      if(a.kind==='offer')return true;
      return act.kind!=='offer'&&ps.hand.filter(q=>!q).length>=2&&
        ps.funds-ps.priceOf(p)>=(ps.shop.level<5?ps.shop.upgradePrice:2);
    });
    if(i>=0&&i!==best){rec.ninePick=['add',n];return i;}
  }
  return best;
}
function deploy(s,ps,rec){
  const list=sources[s.target],field=ops(ps),held=ps.hand.filter(chess);
  const strong=Object.entries(ps.bonds).filter(([i,b])=>b.active&&b.layers>=45&&!ps.gd.bond(i).noStack);
  for(const n of list.slice(0,3)){
    if(field.some(q=>name(ps,q)===n))continue;
    const p=held.find(q=>name(ps,q)===n);
    if(!p)continue;
    for(const q of field.filter(q=>!q.items?.length&&!ps.gd.isGolden(q.id)&&!protect.has(name(ps,q))&&
        !carries(ps,q,s.primary)&&!carries(ps,q,s.target)).sort((a,b)=>ps.gd.chess(a.id).tier-ps.gd.chess(b.id).tier)){
      const k=loc(ps,q);
      if(!ps._legal(p,...k.split(',').map(Number)))continue;
      const after=computeBonds(ps.gd,{board:new Map(ps.board).set(k,p),hand:ps.hand.map(h=>h===p?q:h),
        layers:ps.layers,bondCountBonus:ps.bondCountBonus,m:ps.m});
      if(strong.some(([i,b])=>!after[i]?.active||after[i].tier<b.tier))continue;
      move(ps,p,k,q.dir||'RIGHT',rec.moves);return;
    }
  }
}
function support(s,ps,r,rec){
  const field=ops(ps);
  for(const p of field){
    const u=name(ps,p);
    if(!helpers.includes(u)||u==='空弦'&&r===15)continue;
    const here=loc(ps,p),[a,b]=here.split(',').map(Number),facing=p.dir||'RIGHT';
    const adjacent=u==='Mon3tr',amplify=adjacent||u==='阿米娅';
    const value=q=>{
      if(!chess(q)||q===p)return 0;
      const matches=carries(ps,q,s.target),shared=carries(ps,q,s.primary);
      if(!matches)return shared?8:0;
      if(u==='塞雷娅'&&!['棘刺','溯光星源','迷迭香','罗比菈塔','风絮','折光','帕拉斯','旅骨','夕'].includes(name(ps,q)))return 0;
      if(amplify&&!combat.includes(name(ps,q)))return 0;
      return (shared?12:5)+(combat.includes(name(ps,q))?2:0);
    };
    const score=(row,col,d)=>{
      if(!adjacent)return value(ps.board.get(frontOf(row,col,d).join(',')));
      return field.reduce((v,q)=>{
        const [x,y]=loc(ps,q).split(',').map(Number);
        return v+(Math.max(Math.abs(x-row),Math.abs(y-col))===1?value(q):0);
      },0);
    };
    const original=score(a,b,facing);
    let top=original,choice;
    for(let dx=-2;dx<=2;dx++)for(let dy=-2;dy<=2;dy++){
      const dist=Math.abs(dx)+Math.abs(dy);
      if(dist>(['帕拉斯','阿米娅'].includes(u)?2:1))continue;
      const x=a+dx,y=b+dy,k=x+','+y;
      if((ps.board.has(k)&&ps.board.get(k)!==p)||!ps._legal(p,x,y))continue;
      for(const d of adjacent?[facing]:DIRS){
        const v=score(x,y,d)-dist-0.1*Number(facing!==d);
        if(v<=top||v<4||k===here&&!ps._roomForOutOfRange(p,k,d))continue;
        if(!adjacent&&!carries(ps,ps.board.get(frontOf(x,y,d).join(',')),s.target))continue;
        top=v;choice=[k,d];
      }
    }
    if(choice)move(ps,p,...choice,rec.moves);
  }
}
export function midLayout(s,plan,when,r,ps,rec){
  if(!ready(s,r,ps))return;
  if(when==='before'&&plan==='engine'&&r<=13&&ps.lp>=12)deploy(s,ps,rec);
  if(when==='after')support(s,ps,r,rec);
}
