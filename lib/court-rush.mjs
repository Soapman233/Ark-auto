import {fieldCourt} from './court-policy.mjs';
import {pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {arrangeCourt} from './court-layout.mjs';

const core=['佩佩','阿米娅','Mon3tr'];
const silver='凛御银灰';
const carries=['霍尔海雅','迷迭香','鸿雪'];
const keep=[...carries,'纯烬艾雅法拉','夜莺','铃兰'];
const roles=[...core,silver,...carries];
const chess=p=>p?.kind==='chess';
const name=(ps,p)=>ps.gd.chess(p.id).name;
const board=ps=>[...ps.board.values()].filter(chess);
const owned=ps=>[...board(ps),...ps.hand.filter(chess)];
const names=ps=>new Set(owned(ps).map(p=>name(ps,p)));
const hasAll=set=>core.every(n=>set.has(n));
const active=(ps,id)=>ps.bonds[id]?.active ? ps.bonds[id].layers : 0;
const coreIds=['skillfulShip','preciShip','arcaneShip'];
export const courtFeatures=['round','life','funds','levelPrice','level','slots','elite','peak',
  'skillful','precision','arcane','hasHool','hasRose','coreCount','canLevel','visibleCore'];

export function courtStart(round,ps,cands) {
  if(round<7 || round>11 || ps.shop.level<4 || ps.offers?.length) return null;
  const pool=new Set([...ps.m.pool.entries.keys()].map(id=>ps.gd.chess(id).name));
  if(!hasAll(pool))return null;
  const own=names(ps),seen=new Set(cands.filter(c=>c.act.kind==='buy').map(c=>ps.shop.slots[c.act.idx])
    .filter(chess).map(p=>name(ps,p)));
  const x=[round,ps.lp,ps.funds,ps.shop.upgradePrice??0,ps.shop.level,ps.hand.filter(p=>!p).length,
    owned(ps).filter(p=>ps.gd.isGolden(p.id)).length,Math.max(0,...Object.values(ps.bonds).filter(b=>b.active).map(b=>b.layers)),
    ...coreIds.map(id=>active(ps,id)),+own.has(carries[0]),+own.has(carries[1]),core.filter(n=>own.has(n)).length,
    +cands.some(c=>c.act.kind==='level'),core.filter(n=>seen.has(n)).length];
  if(!x.every(Number.isFinite)) throw Error('升五本特征无效');
  return {round,x,silver:pool.has(silver)};
}

// Only redirect actions already scored by the economy network. First open
// the fifth shop tier. Keep the existing line until the three parts are owned.
export function courtPick(ps,cands,logits,best,rec,r) {
  const own=names(ps);
  if(ps.offers?.length){
    for(const n of [...core,silver,...carries]){
      if(own.has(n))continue;
      const i=cands.findIndex(({act})=>{
        const p=act.kind==='offer' && ps.offers[0].slots[act.idx];
        return chess(p) && name(ps,p)===n;
      });
      if(i>=0){
        (rec.rewards??=[]).push(n);
        return i;
      }
    }
    return best;
  }
  const buys=new Map();
  cands.forEach(({act},i)=>{
    if(act.kind!=='buy')return;
    const p=ps.shop.slots[act.idx];
    if(chess(p))buys.set(name(ps,p),i);
  });
  rec.seen=[...new Set([...(rec.seen??[]),...roles.filter(n=>buys.has(n))])];
  if(ps.shop.level===4 && r<=11){
    const i=cands.findIndex(c=>c.act.kind==='level');
    if(i>=0 && (ps.lp>=10 || r>=10)){
      rec.level={cost:ps.shop.upgradePrice,funds:ps.funds,redirected:i!==best};
      return i;
    }
  }
  const stack=active(ps,'preciShip')>0 || own.has('霍尔海雅');
  const desired=[...core,silver,...(stack?carries:[])];
  if(rec.buys.length<3 && r<=12){
    for(const n of desired){
      if(own.has(n) || !buys.has(n))continue;
      if(n===silver && !own.has('佩佩') && !active(ps,'skillfulShip')) continue;
      const i=buys.get(n);
      if(i!==best)rec.buys.push(n);
      return i;
    }
  }
  const pieces=owned(ps);
  const last=({act})=>{
    if(act.kind!=='sell')return false;
    const p=ps.find(act.uid)?.piece;
    if(!chess(p))return false;
    const n=name(ps,p);
    if(!desired.includes(n))return false;
    return !pieces.some(q=>q.uid!==p.uid && name(ps,q)===n);
  };
  if(!last(cands[best]))return best;
  const i=cands.map((_,i)=>i).sort((a,b)=>logits[b]-logits[a]).find(i=>!last(cands[i]));
  if(i===undefined)return best;
  rec.kept++;
  return i;
}

export function rushField(ps,rec,r) {
  const own=names(ps);
  rec.owned=roles.filter(n=>own.has(n));
  if(hasAll(own) && (r<=12 || ps.lp>10))fieldCourt(ps,rec,keep);
}

export function rushLayout(ps) {
  const units=board(ps);
  if(!hasAll(new Set(units.map(p=>name(ps,p)))))return [];
  // When SilverAsh is absent, bring the strongest active bond behind Pepe.
  const score=p=>Math.max(0,...pieceBonds(ps.gd,p,ps.m?.rules).map(id=>active(ps,id)));
  const rear=units.find(p=>name(ps,p)===silver && score(p)>0) ??
    units.filter(p=>carries.includes(name(ps,p)) && score(p)>0).sort((a,b)=>score(b)-score(a))[0];
  return arrangeCourt(ps,true,rear?name(ps,rear):null).moves;
}
