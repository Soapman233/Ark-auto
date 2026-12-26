import {computeBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {quartet,pepe,silver,rabbit,ops,own,chess,name,move,loc,align} from './silver-line.mjs';
import {inspectCourt} from './court-layout.mjs';
import {elitePick} from './eight-elite.mjs';

const skill='skillfulShip';
const supports=['隐德来希','帕拉斯','华法琳'];
const keep=new Set([...quartet,...supports,'迷迭香','霍尔海雅','卡达','鸿雪','纯烬艾雅法拉']);
const complete=names=>quartet.every(n=>names.has(n));

// Each of the four operators costs four and appears at tier five. Buy a
// missing piece from an offer before considering paid rolls. The sustain
// route only starts with a real Pepe line or a near-complete quartet.
function outlook(r,m,ps,state){
  if(r<7||r>15||ps.lp<10||ps.shop.level<4||!m.bondPlayable(skill))return null;
  const pieces=own(ps),held=new Set(pieces.map(p=>name(ps,p)));
  const parts=quartet.filter(n=>held.has(n)).length;
  const layers=ps.bonds[skill]?.layers??0;
  if(layers>=999||r>=14&&(parts<4||layers<(r===14?400:800)))return null;
  if(r>=11&&parts<2||r>=12&&parts<3||r>=13&&parts<4)return null;
  if(state.mode==='sustain'&&parts<3&&(!held.has(pepe)||parts<2))return null;
  if(parts<4){
    if(ps.lp<12)return null;
    const pool=new Set([...m.pool.entries.keys()].map(id=>ps.gd.chess(id).name));
    if(!complete(pool))return null;
  }
  const rival=Math.max(0,...Object.entries(ps.bonds).filter(([k,b])=>
    k!==skill&&b.active&&!ps.gd.bond(k).noStack).map(([,b])=>b.layers));
  if(r>=10&&rival>=300&&rival<=500&&rival-layers>=100)return null;
  return {pieces,held,parts,layers};
}

// A read-only probe until the caller commits a distinct candidate. State is
// local to this policy and match. Never annotate the reference action log.
export function courtPick(r,m,ps,cands,logits,best,rec,state){
  const progress=state.courtRound===r?state.courtChanges:0;
  if(progress>=4)return best;
  const view=outlook(r,m,ps,state);
  if(!view)return best;
  const {held,pieces,parts}=view,act=cands[best].act;
  const commit=(i,reason)=>{
    if(i===best)return best;
    state.courtRound=r;
    state.courtChanges=progress+1;
    state.courtReason=reason;
    return i;
  };
  const slot=a=>a.kind==='buy'?ps.shop.slots[a.idx]:a.kind==='offer'?ps.offers?.[0]?.slots[a.idx]:null;
  const open=ps.hand.filter(p=>!p).length;
  const roll=ps.shop.freeRefreshes>0?0:ps.shop.refreshPrice??1;
  const selected=slot(act);
  const tier=ps.shop.level,upgrade=ps.shop.upgradePrice??Infinity;
  if(r<=13){
    if(chess(selected)&&(ps.completesChessMerge(selected.id)||
        quartet.includes(name(ps,selected))&&!held.has(name(ps,selected))))return best;
    const offers=[];
    for(const [i,{act:a}] of cands.entries()){
      const p=slot(a);
      if(!chess(p)||p.sold)continue;
      const n=name(ps,p);
      if(held.has(n))continue;
      const core=quartet.includes(n);
      if(!core&&!(parts===4&&supports.includes(n)&&r<=12))continue;
      if(a.kind==='buy'){
        if(!open||ps.priceOf(p)>ps.funds)continue;
        if(tier<5&&ps.funds-ps.priceOf(p)<upgrade)continue;
        if(!core&&(open<2||act.kind==='level'))continue;
      }
      const priority=core?[pepe,silver,rabbit,'Mon3tr'].indexOf(n):4+supports.indexOf(n);
      offers.push({i,n,priority});
    }
    if(offers.length){
      const {i,n}=offers.sort((a,b)=>a.priority-b.priority||logits[b.i]-logits[a.i])[0];
      return commit(i,n);
    }
    if(state.mode==='build'&&tier===4&&r>=8&&r<=10&&open&&
        (parts||view.layers>=50)&&ps.funds>=upgrade+roll+4&&['refresh','end'].includes(act.kind)){
      const i=cands.findIndex(c=>c.act.kind==='level');
      if(i>=0)return commit(i,'升五本');
    }
    if(parts>=3&&held.has(pepe)&&ps.lp>=12&&r<=12){
      // Reuse the visible merge/projection proposals on a private log.
      const i=elitePick('merge',r,ps,cands,logits,best,best,{});
      if(i!==best)return commit(i,'精锐佩佩');
    }
    if(state.mode==='build'&&parts===3&&r<=11&&tier>=5&&open&&state.courtRoll!==r&&
        !ps.shop.frozen&&ps.funds>=roll+4&&act.kind==='end'){
      const i=cands.findIndex(c=>c.act.kind==='refresh');
      if(i>=0){state.courtRoll=r;return commit(i,'补最后一人');}
    }
  }
  if(!['sell','bench'].includes(act.kind)||parts<2)return best;
  const from=ps.find(act.uid),p=from?.piece;
  if(!chess(p))return best;
  const n=name(ps,p);
  if(!quartet.includes(n)&&!(parts===4&&supports.includes(n)&&r<=13))return best;
  if(act.kind==='bench'&&parts<4)return best;
  const same=act.kind==='bench'?ops(ps):pieces;
  if(same.some(q=>q.uid!==p.uid&&name(ps,q)===n&&(!ps.gd.isGolden(p.id)||ps.gd.isGolden(q.id))))return best;
  const i=cands.map((_,j)=>j).filter(j=>!['sell','bench','field'].includes(cands[j].act.kind))
    .sort((a,b)=>logits[b]-logits[a])[0];
  return i===undefined?best:commit(i,'保留'+n);
}

// Only replace a weak unpromoted unit when the resulting board preserves
// mature bonds. The generator gets the actual board before calculating its
// placement, and the final trace below reflects only applied moves.
function fieldCore(ps,rec){
  const board=ops(ps);
  const missing=quartet.filter(n=>!board.some(p=>name(ps,p)===n));
  if(missing.length!==1)return;
  const p=ps.hand.find(q=>chess(q)&&name(ps,q)===missing[0]);
  if(!p)return;
  const choices=board.filter(q=>!q.items?.length&&!ps.gd.isGolden(q.id)&&!keep.has(name(ps,q))&&ps.gd.chess(q.id).tier<=4)
    .sort((a,b)=>ps.gd.chess(a.id).tier-ps.gd.chess(b.id).tier);
  for(const q of choices){
    const key=loc(ps,q);
    if(!ps._legal(p,...key.split(',').map(Number)))continue;
    const next=computeBonds(ps.gd,{m:ps.m,board:new Map(ps.board).set(key,p),
      hand:ps.hand.map(v=>v===p?q:v),layers:ps.layers,bondCountBonus:ps.bondCountBonus});
    if(!next[skill]?.active||Object.entries(ps.bonds).some(([id,b])=>b.active&&
      (b.layers>=100||ps.gd.bond(id).isCore)&&(!next[id]?.active||next[id].tier<b.tier)))continue;
    move(ps,p,key,q.dir||'RIGHT',rec.moves);
    return;
  }
}

export function courtLayout(when,r,m,ps,rec,state){
  if(r<8||outlook(r,m,ps,state)?.parts!==4)return;
  if(when==='before'){
    if(r<=13&&ps.lp>=12)fieldCore(ps,rec);
    return;
  }
  if(when!=='after'||!ps.bonds[skill]?.active||!complete(new Set(ops(ps).map(p=>name(ps,p)))))return;
  const current=inspectCourt(ps);
  if(!(current.full&&current.behind===silver)){
    // Prefer a previously successful center while the public terrain permits it.
    const last=state.mode==='sustain'&&state.courtAt===r-1?state.courtCenter:null;
    const score=last&&r<=13?key=>key===last?30:0:null;
    align(ps,rec.moves,false,null,score);
  }
  rec.court=inspectCourt(ps);
  if(rec.court.full&&rec.court.behind===silver){
    state.courtAt=r;
    state.courtCenter=loc(ps,ops(ps).find(q=>name(ps,q)===pepe));
  }
}
