// Offline N20 experiment. A gate chooses once, at the first actual
// disagreement with the desktop purchase rule. It never sees later rolls.
import assert from 'node:assert/strict';
import {formation} from './preset-formation.mjs';
import {courtPick} from './special-court.mjs';
import {pallasPick,sargonPick} from './special-operators.mjs';
import {predict} from './preset-fit.mjs';

const extra={xiexu:'kjeragShip',ursus:'kjeragShip',sargon:'swiftShip',
  precision:'siracusaShip',iberia:'arcaneShip'};
export const required=s=>[s.main,extra[s.id]].filter(Boolean);
const chess=p=>p?.kind==='chess';
const name=(ps,p)=>chess(p)?ps.gd.chess(p.id).name:null;
const slot=(ps,a)=>a.kind==='buy'?ps.shop.slots[a.idx]:a.kind==='offer'?ps.offers[0]?.slots[a.idx]:null;
const base=(ps,p)=>ps.gd.baseIdOf(p.id);

// Model the desktop's fully observed, synchronized solo shop. There is no
// OCR uncertainty or countdown in a simulation. Compare legal actions only.
export function desktopPick(style,ps,cands,best,sold){
  const a=cands[best].act;
  if(style.status!=='rules'||a.kind!=='buy'||ps.offers?.length||!ps.hand.some(p=>!p))return best;
  const old=slot(ps,a);
  const n=name(ps,old);
  if(!n||old.sold||style.core.includes(n)||ps.gd.isGolden(old.id))return best;
  const price=ps.priceOf(old);
  if(price<=0||price>ps.funds)return best;
  const held=[...ps.hand,...ps.board.values()].filter(chess);
  if(held.some(p=>name(ps,p)===n))return best;
  const golden=new Set(held.filter(p=>ps.gd.isGolden(p.id)).map(p=>name(ps,p)));
  const options=[];
  for(const [i,{act}] of cands.entries()){
    if(act.kind!=='buy')continue;
    const p=slot(ps,act),target=name(ps,p),rank=style.core.indexOf(target);
    if(rank<0||p.sold||ps.priceOf(p)!==price||ps.gd.isGolden(p.id)||
      golden.has(target)||sold.has(base(ps,p)))continue;
    options.push({i,rank,idx:act.idx});
  }
  return options.sort((a,b)=>a.rank-b.rank||a.idx-b.idx)[0]?.i??best;
}

function proposal(s,m,ps,cands,logits,best,state){
  const a=cands[best].act,r=m.round;
  if(r>15||ps.lp<8)return best;
  const old=slot(ps,a);
  if(chess(old)&&(s.core.includes(name(ps,old))||ps.completesChessMerge(old.id)))return best;
  if(s.id==='court')return courtPick(r,m,ps,cands,logits,best,{},state);
  if(s.id==='assist'||s.id==='sargon'){
    const fn=s.id==='assist'?pallasPick:sargonPick;
    const choice=fn(r,m,ps,cands,logits,best,{},state);
    if(choice!==best)return choice;
  }
  const held=ps.allChess(),owned=new Set(held.map(p=>name(ps,p)));
  const cores=s.core.filter(n=>owned.has(n)).length;
  const low=['xiexu','siracusa','kjerag'].includes(s.id);
  // Count from reaching tier two. Never block a second level attempt
  // indefinitely, or spend paid rolls on a missing component.
  const hold=low&&ps.shop.level===2&&state.two===r&&r<=6&&a.kind==='level'&&ps.lp>=12;
  if((a.kind==='sell'||a.kind==='bench')&&cores>=2&&ps.bonds[s.main]?.active&&ps.lp>=10){
    const p=ps.find(a.uid)?.piece,n=name(ps,p);
    if(n&&s.core.includes(n)&&held.filter(q=>name(ps,q)===n).length===1&&ps.hand.some(q=>!q)){
      const i=cands.map((_,j)=>j).filter(j=>['equip','end','field'].includes(cands[j].act.kind))
        .sort((i,j)=>logits[j]-logits[i])[0];
      return i??best;
    }
  }
  if(!hold&&!['refresh','end','offer','buy'].includes(a.kind))return best;
  if(a.kind==='buy'&&(!chess(old)||owned.has(name(ps,old))))return best;
  const candidates=[];
  for(const [i,{act}] of cands.entries()){
    const field=act.kind==='field';
    if(field&&(!['end','refresh'].includes(a.kind)||ps.deployCount>=ps.deployCap))continue;
    const p=field?ps.find(act.uid)?.piece:slot(ps,act);
    const n=name(ps,p);
    if(!n||p.sold||state.sold.has(base(ps,p))||(!field&&owned.has(n)))continue;
    const core=s.core.includes(n),bonds=ps.gd.chess(p.id).bonds;
    const pair=extra[s.id],bridge=pair&&bonds.includes(pair)&&!ps.bonds[pair]?.active;
    const extension=s.id==='victoria'&&bonds.includes(s.main)&&(ps.bonds[s.main]?.count??0)<6;
    if(!core&&!(cores>0&&(bridge||extension)))continue;
    if(field&&[...ps.board.values()].some(q=>name(ps,q)===n))continue;
    if(act.kind==='buy'){
      if(ps.funds-ps.priceOf(p)<(hold?1:2)||!ps.hand.some(q=>!q))continue;
      if(a.kind==='buy'&&ps.priceOf(p)>ps.priceOf(old))continue;
    }
    if(act.kind==='offer'&&a.kind!=='offer')continue;
    const priority=Number(field)*5+Number(core)*3+Number(bridge)+Number(s.core[0]===n);
    candidates.push({i,priority});
  }
  candidates.sort((a,b)=>b.priority-a.priority||logits[b.i]-logits[a.i]);
  return candidates[0]?.i??best;
}

export function policy(style,variant,changes,rounds,weights){
  const state={mode:({court:'build',assist:'merge',sargon:'grow'})[style.id]};
  let decision=null,first=null,overrides=0;
  function pick(m,ps,cands,logits,best){
    const r=m.round;
    if(state.round!==r){state.round=r;state.sold=new Set();state.used=false;state.modified=false;}
    if(ps.shop.level===2)state.two??=r;
    const current=state.used||variant==='raw'?best:desktopPick(style,ps,cands,best,state.sold);
    let i=current;
    if(['guided','learned'].includes(variant)&&decision!==false&&!state.modified){
      const alt=proposal(style,m,ps,cands,logits,current,state);
      if(alt!==current){
        if(decision===null){
          const names=new Set(ps.allChess().map(p=>name(ps,p)));
          const kind=cands[alt].act.kind;
          first={id:style.id,kind,round:r,hp:ps.lp,funds:ps.funds,level:ps.shop.level,
            core:style.core.filter(n=>names.has(n)).length,active:!!ps.bonds[style.main]?.active,
            gap:Math.min(16,Math.max(0,logits[best]-logits[alt]))};
          decision=variant==='guided'||predict(weights,first)>0;
        }
        if(decision){i=alt;state.modified=true;overrides++;}
      }
    }
    assert.ok(cands[i]);
    const act=cands[i].act;
    if(act.kind==='sell'){
      const p=ps.find(act.uid)?.piece;
      if(chess(p))state.sold.add(base(ps,p));
    }
    if(i!==best){
      if(act.kind==='buy')state.used=true;
      changes.push({r,from:cands[best].act.kind,to:act.kind,name:name(ps,slot(ps,act)),
        source:i===current?'desktop':'guided'});
    }
    return i;
  }
  function layout(m,ps,inspectCourt,courtLayout){
    const r=m.round;
    if(style.id==='court'&&decision){
      const rec={moves:[]};
      for(const step of ['before','after'])courtLayout(step,r,m,ps,rec,state);
      if(rec.moves.length)changes.push({r,layout:rec.moves,source:'guided'});
    }
    const pieces=[...ps.board.values()].filter(chess);
    const members=pieces.map(p=>name(ps,p));
    const count=style.core.filter(n=>members.includes(n)).length;
    const court=style.id==='court'&&count===4?inspectCourt(ps):null;
    const formed=formation(style,ps,court);
    const double=pieces.filter(p=>name(ps,p)==='帕拉斯'&&ps.gd.isGolden(p.id)).length>=2;
    rounds.push({r,lp:ps.lp,level:ps.shop.level,count,formed,double,active:!!ps.bonds[style.main]?.active,
      target:ps.bonds[style.main]?.layers??0});
  }
  return {pick,layout,metrics:()=>({first,overrides})};
}
