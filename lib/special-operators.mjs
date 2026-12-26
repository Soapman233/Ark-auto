import {computeBonds,pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {chess,name,ops,quartet} from './silver-line.mjs';

const aid='deputShip',sargon='sargonShip';
const removal=kind=>kind==='sell'||kind==='bench';
const fullCourt=(ps,field)=>quartet.every(n=>field.some(p=>name(ps,p)===n));
const highRival=(ps,id)=>Object.entries(ps.bonds).some(([k,b])=>
  k!==id&&b.active&&b.layers>500&&!ps.gd.bond(k).noStack);

// During baseline replay only per-proposal state may change. Bound buys,
// rerolls and redirects independently, even if the network repeats a sale.
function budget(state,r){
  return state.operatorRound===r?state.operatorActions:[];
}
function commit(state,r,best,i,kind){
  const used=budget(state,r);
  if(i<0||i===best||used.length>=3||used.includes(kind))return best;
  state.operatorRound=r;
  state.operatorActions=[...used,kind];
  return i;
}
function keep(state,r,cands,logits,best){
  const again=budget(state,r).includes('keep');
  const options=cands.map((_,i)=>i).filter(i=>{
    const k=cands[i].act.kind;
    return k==='end'||!again&&['equip','link','buy','refresh'].includes(k);
  });
  const i=options.sort((a,b)=>logits[b]-logits[a])[0];
  return commit(state,r,best,i??-1,again?'finish':'keep');
}

function shop(ps,cands,logits){
  const offers=[];
  if(!ps.hand.some(p=>!p))return offers;
  for(const [i,{act}] of cands.entries()){
    if(act.kind!=='buy')continue;
    const p=ps.shop.slots[act.idx];
    if(!chess(p)||p.sold||ps.priceOf(p)>ps.funds)continue;
    offers.push({i,card:name(ps,p),merge:ps.completesChessMerge(p.id),price:ps.priceOf(p)});
  }
  return offers.sort((a,b)=>Number(b.merge)-Number(a.merge)||logits[b.i]-logits[a.i]);
}

// The economy adapter's field action takes the first legal empty cell in
// this area. Preview the transfer on copies, including hand-counted bonds.
function preview(ps,board,hand){
  return computeBonds(ps.gd,{m:ps.m,board,hand,layers:ps.layers,bondCountBonus:ps.bondCountBonus});
}
function deploy(ps,cands,eligible){
  if(!(ps.deployCount<ps.deployCap))return -1;
  return cands.findIndex(({act})=>{
    if(act.kind!=='field')return false;
    const p=ps.hand.find(u=>u?.uid===act.uid);
    if(!chess(p)||!eligible(p))return false;
    for(let x=9;x<=12;x++)for(let y=2;y<=10;y++){
      const key=x+','+y;
      if(ps.board.has(key)||!ps._legal(p,x,y))continue;
      const next=preview(ps,new Map(ps.board).set(key,p),ps.hand.map(q=>q===p?null:q));
      return !Object.entries(ps.bonds).some(([id,b])=>b.active&&b.layers>=200&&
        (!next[id]?.active||next[id].tier<b.tier));
    }
    return false;
  });
}

export function pallasPick(r,m,ps,cands,logits,best,rec,state){
  const merge=state.mode==='merge';
  if(!merge&&state.mode!=='level'||r<8||r>15||ps.lp<12||ps.offers?.length||
    ps.shop.level<4||!ps.bonds[aid]||!m.bondPlayable(aid))return best;
  const act=cands[best].act;
  if(!removal(act.kind)&&!['refresh','end','level'].includes(act.kind))return best;
  const field=ops(ps);
  if(fullCourt(ps,field))return best;
  const held=ps.allChess(),pa=held.filter(p=>name(ps,p)==='帕拉斯');
  const elite=pa.filter(p=>ps.gd.isGolden(p.id)),copies=pa.length-elite.length;
  const rose=held.some(p=>name(ps,p)==='迷迭香');
  if(removal(act.kind)){
    if(elite.length<2||!elite.some(p=>p.uid===act.uid&&field.includes(p)))return best;
    return keep(state,r,cands,logits,best);
  }
  if(elite.length>=2){
    if(act.kind!=='end'||elite.filter(p=>field.includes(p)).length>=2)return best;
    return commit(state,r,best,deploy(ps,cands,p=>elite.includes(p)),'field');
  }
  if(r>14||ps.bonds[aid].layers>500||highRival(ps,aid)||!pa.length&&!rose)return best;
  const offers=shop(ps,cands,logits);
  const primary=offers.find(o=>o.card==='帕拉斯');
  const support=offers.find(o=>o.card==='迷迭香'&&pa.length);
  // A guaranteed promotion outranks a speculative upgrade. Avoid abandoning
  // other merges to chase a shop that may not deliver the next copy.
  const instant=[primary,support].find(o=>o?.merge);
  if(instant)return commit(state,r,best,instant.i,'buy');
  if(offers.some(o=>o.merge)||r===14||ps.hand.filter(p=>!p).length<2)return best;
  const roll=ps.shop.freeRefreshes>0?0:ps.shop.refreshPrice??1;
  const reserve=ps.funds-Math.max(0,ps.shop.upgradePrice)-roll;
  const add=primary??(!rose?support:null);
  if(add&&(merge||act.kind!=='level'&&copies===1)&&ps.funds>=add.price+roll)
    return commit(state,r,best,add.i,'buy');
  if(merge){
    // One extra roll at five for a pair. Never spend the last purchase price.
    if(act.kind==='level'&&ps.shop.level===5&&copies>=2&&r<=12&&ps.funds>=roll+4)
      return commit(state,r,best,cands.findIndex(c=>c.act.kind==='refresh'),'roll');
    return best;
  }
  // Rushing six without an elite cost clears in the earlier five-to-six probe.
  const ready=ps.shop.level===4? r<=11&&pa.length&&rose :
    ps.shop.level===5&&r>=11&&elite.length===1&&copies>0&&rose;
  if(!ready||reserve<3||offers.some(o=>['帕拉斯','迷迭香','罗比菈塔','安哲拉'].includes(o.card)))return best;
  return commit(state,r,best,cands.findIndex(c=>c.act.kind==='level'),'level');
}

export function sargonPick(r,m,ps,cands,logits,best,rec,state){
  const grow=state.mode==='grow';
  if(!grow&&state.mode!=='hold'||r<(grow?9:11)||r>15||ps.lp<10||ps.offers?.length||
    !m.bondPlayable(sargon))return best;
  const b=ps.bonds[sargon],act=cands[best].act;
  if(!b||b.layers<(grow?40:100)||!removal(act.kind)&&!['refresh','end'].includes(act.kind))return best;
  const field=ops(ps);
  if(fullCourt(ps,field))return best;
  const source=p=>['鸿雪','佩佩','异客'].includes(name(ps,p));
  if(removal(act.kind)){
    const loc=ps.find(act.uid),p=loc?.piece;
    if(!b.active||!chess(p)||!field.includes(p))return best;
    const board=new Map(ps.board),hand=ps.hand.slice();
    if(!board.delete(loc.key))return best;
    if(act.kind==='bench'){
      const slot=hand.findIndex(q=>!q);
      if(slot<0)return best;
      hand[slot]=p;
    }
    const next=preview(ps,board,hand)[sargon];
    const skill=ps.bonds.skillfulShip;
    if(name(ps,p)==='佩佩'&&r<15&&skill?.active&&skill.layers>=300&&
        skill.layers<=500&&skill.layers>=b.layers+60)return best;
    const unique=source(p)&&!field.some(q=>q!==p&&name(ps,q)===name(ps,p));
    if(next?.active&&(!grow||!unique||b.layers>500))return best;
    return keep(state,r,cands,logits,best);
  }
  if(!grow||ps.lp<12)return best;
  if(!b.active){
    const i=deploy(ps,cands,p=>pieceBonds(ps.gd,p,ps.m.rules).includes(sargon)&&
      !field.some(q=>ps.gd.baseIdOf(q.id)===ps.gd.baseIdOf(p.id)));
    if(i>=0)return commit(state,r,best,i,'field');
  }
  if(r>14||b.layers>500||highRival(ps,sargon))return best;
  const offers=shop(ps,cands,logits);
  const buy=offers.find(o=>['鸿雪','佩佩','异客'].includes(o.card)&&
    (o.merge||r<=13&&!ps.allChess().some(p=>name(ps,p)===o.card)&&
      ps.hand.filter(p=>!p).length>=2&&ps.funds>=o.price+1));
  if(!buy||!buy.merge&&offers.some(o=>o.merge))return best;
  return commit(state,r,best,buy.i,'buy');
}
