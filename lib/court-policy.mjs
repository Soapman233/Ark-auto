import {computeBonds} from '../.runtime/engine/server/match/bondsMeta.js';

export const courtFeatures=['round','health','shopLevel','funds','freeSlots','activePeak',
  'precision','arcane','skillful','hasPepe','hasHool','hasAmiya','hasMon','hasWarfarin',
  'availableCore','eliteCount'];
const roles=['佩佩','阿米娅','Mon3tr','凛御银灰'];
const name=(p,ps)=>ps.gd.chess(p.id)?.name;
const chess=p=>p?.kind==='chess';
const layers=(ps,id)=>ps.bonds[id]?.active ? ps.bonds[id].layers : 0;
const boardOf=ps=>[...ps.board.values()].filter(chess);
const owned=ps=>new Set([...boardOf(ps),...ps.hand.filter(chess)].map(p=>name(p,ps)));

// At most one route selection in the match. A shop card is available only if
// the upstream policy actually enumerates its purchase as a legal candidate.
export function courtStart(r,ps,actions) {
  if(r<7 || r>12 || ps.offers?.length || ps.shop.level<4) return null;
  const own=owned(ps);
  const shop=new Set(actions.filter(c=>c.act.kind==='buy').map(c=>ps.shop.slots[c.act.idx])
    .filter(chess).map(p=>name(p,ps)));
  const possible=c=>own.has(c)||shop.has(c);
  if(!possible('佩佩') && !(own.has('霍尔海雅') && ['华法琳','Mon3tr','阿米娅'].some(possible))) return null;
  const x=[r,ps.lp,ps.shop.level,ps.funds,ps.hand.filter(p=>!p).length,
    Math.max(0,...Object.values(ps.bonds).filter(b=>b.active).map(b=>b.layers)),
    ...['preciShip','arcaneShip','skillfulShip'].map(id=>layers(ps,id)),
    ...['佩佩','霍尔海雅','阿米娅','Mon3tr','华法琳'].map(k=>Number(own.has(k))),
    roles.filter(possible).length,boardOf(ps).filter(p=>ps.gd.isGolden(p.id)).length];
  if(!x.every(Number.isFinite)) throw Error('四合院输入无效');
  return {round:r,x};
}

// Keep one of each available component. Additional spending is limited to
// two redirected purchases per round. No change to the shop, budget or RNG.
export function courtPick(ps,actions,logits,best,record) {
  if(ps.offers?.length) return best;
  const own=owned(ps);
  const targets=roles.slice(0,3);
  if(own.has('佩佩')) targets.push('凛御银灰');
  if(record.buys.length<2) {
    for(const target of targets){
      if(own.has(target)) continue;
      const i=actions.findIndex(({act})=>act.kind==='buy' && chess(ps.shop.slots[act.idx]) &&
        name(ps.shop.slots[act.idx],ps)===target);
      if(i<0) continue;
      if(i!==best) record.buys.push(target);
      return i;
    }
  }
  const protectedSale=({act})=>{
    if(act.kind!=='sell') return false;
    const p=ps.find(act.uid)?.piece;
    if(!chess(p)) return false;
    const n=name(p,ps);
    if(!targets.includes(n)) return false;
    return ![...boardOf(ps),...ps.hand.filter(chess)].some(q=>q.uid!==p.uid && name(q,ps)===n);
  };
  if(!protectedSale(actions[best])) return best;
  const pick=actions.map((_,i)=>i).sort((a,b)=>logits[b]-logits[a]).find(i=>!protectedSale(actions[i]));
  if(pick===undefined) return best;
  record.kept++;
  return pick;
}

// Evaluate actual activation before exchanging an unequipped board piece.
// The engine handles the transaction and will generate the final placement.
export function fieldCourt(ps,record,protect=[]) {
  const own=owned(ps);
  if(!own.has('佩佩') && !own.has('霍尔海雅')) return;
  const target=own.has('佩佩') ? roles : ['霍尔海雅','阿米娅','Mon3tr'];
  const protectedNames=new Set([...target,'华法琳','霍尔海雅',...protect]);
  for(const n of target) {
    if(!own.has(n) || boardOf(ps).some(p=>name(p,ps)===n)) continue;
    const incoming=ps.hand.find(p=>chess(p)&&name(p,ps)===n);
    if(!incoming) continue;
    const old=ps.activatedLayers();
    const candidates=[];
    for(const [key,out] of ps.board) {
      if(!chess(out) || out.items?.length || protectedNames.has(name(out,ps))) continue;
      const [row,col]=key.split(',').map(Number);
      if(!ps._legal(incoming,row,col)) continue;
      const board=new Map(ps.board);
      board.set(key,incoming);
      const hand=ps.hand.map(p=>p===incoming ? out : p);
      const states=computeBonds(ps.gd,{board,hand,layers:ps.layers,bondCountBonus:ps.bondCountBonus,m:ps.m});
      if(Object.entries(ps.bonds).some(([id,b])=>b.active && b.layers>=100 && !states[id]?.active)) continue;
      const next=Object.values(states).reduce((s,b)=>s+(b.active?b.layers:0),0);
      const cost=old-next+Number(ps.gd.isGolden(out.id))*36+ps.gd.chess(out.id).tier*2;
      candidates.push({out,row,col,cost});
    }
    const pick=candidates.sort((a,b)=>a.cost-b.cost)[0];
    if(!pick || pick.cost>60) continue;
    const {out,row,col}=pick;
    const result=ps.move(incoming.uid,{area:'board',row,col},out.dir||'RIGHT');
    if(!result?.ok || ps.find(incoming.uid)?.area!=='board') throw Error('四合院上场失败 '+JSON.stringify(result));
    record.swaps.push([name(out,ps),n]);
  }
}
