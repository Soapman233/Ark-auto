// Offline sequence policy. All changes are selected from real candidates, and
// the next step rechecks the updated board. No hand or resource edits.
import assert from 'node:assert/strict';
import {computeBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {desktopPick} from './preset-policy.mjs';
import {formation} from './preset-formation.mjs';
import {lateProposal} from './lineup-late.mjs';
import {arrangeCourt,inspectCourt} from './court-layout.mjs';
import {rankScore} from './bond-ranker.mjs';

const chess=p=>p?.kind==='chess';
const name=(ps,p)=>chess(p)?ps.gd.chess(p.id).name:null;
const boardOf=ps=>[...ps.board.values()].filter(chess);
const piece=(ps,a)=>a.kind==='buy'?ps.shop.slots[a.idx]:a.kind==='offer'?ps.offers[0]?.slots[a.idx]:
  a.uid!=null?ps.find(a.uid)?.piece:null;
const card=(ps,a)=>name(ps,piece(ps,a));
const core=(s,ps,arr)=>s.core.filter(n=>arr.some(p=>name(ps,p)===n));
const distinct=(a,b)=>a.filter(n=>b.includes(n));
const sorted=(rows,logits)=>rows.sort((a,b)=>b.score-a.score||logits[b.i]-logits[a.i])[0];
const names=['佩佩','凛御银灰','Mon3tr','阿米娅','鸿雪','帕拉斯'];
export const features=['round','life','shop','funds','space','cap','deployed','held','fielded','target','active',
  'highest','gap','court','sargon','assist','clear','field','offer','buy','protect','stack',...names];
export const threshold=.25;
const priorities=s=>s.id==='court'?names.slice(0,4):s.core;
const protectedBonds=(ps,s,next)=>Object.entries(ps.bonds).every(([id,b])=>{
  if(!b.active||ps.gd.bond(id)?.noStack)return true;
  if(id!==s.main&&b.layers<100&&!ps.gd.bond(id)?.isCore)return true;
  return next[id]?.active&&next[id].tier>=b.tier;
});

function projected(s,ps,p,out){
  const board=new Map(ps.board),hand=ps.hand.slice();
  if(out){
    const idx=hand.indexOf(null);
    if(idx<0||!board.delete(ps.find(out.uid).key))return null;
    hand[idx]=out;
  }
  const slot=hand.indexOf(p);
  if(slot<0)return null;
  hand[slot]=null;
  const view=Object.create(ps);
  view.board=board;
  // The simulator's field action uses the first free legal tile in this order.
  for(let r=9;r<=12;r++)for(let c=2;c<=10;c++){
    const key=r+','+c;
    if(board.has(key)||!view._legal(p,r,c))continue;
    board.set(key,p);
    const next=computeBonds(ps.gd,{board,hand,m:ps.m,layers:ps.layers,bondCountBonus:ps.bondCountBonus});
    if(!protectedBonds(ps,s,next))return null;
    return next;
  }
  return null;
}

export function openSlot(s,ps,cands,logits,ctx){
  const board=boardOf(ps),on=core(s,ps,board),rank=priorities(s);
  const free=ps.deployCount<ps.deployCap;
  const options=[];
  const tokenOwners=new Set([...ps.board.values()].filter(p=>p.kind==='token').map(p=>p.ownerUid));
  for(const p of ps.hand){
    const n=name(ps,p);
    if(!rank.includes(n)||on.includes(n)||ctx.benched.has(p.uid))continue;
    const priority=rank.length-rank.indexOf(n);
    if(free){
      const i=cands.findIndex(({act:a})=>a.kind==='field'&&a.uid===p.uid);
      if(i>=0&&projected(s,ps,p))options.push({i,score:priority,n,uid:p.uid,kind:'field'});
      continue;
    }
    if(!ps.hand.includes(null)||ctx.swaps>=1)continue;
    for(const [i,{act:a}] of cands.entries()){
      if(a.kind!=='bench'||tokenOwners.has(a.uid))continue;
      const q=ps.find(a.uid)?.piece,old=name(ps,q);
      if(!old||s.core.includes(old)||q.items?.length||ps.gd.isGolden(q.id))continue;
      const next=projected(s,ps,p,q);
      if(!next)continue;
      const fee=ps.gd.chess(q.id).tier;
      const improves=(next[s.main]?.tier??0)>(ps.bonds[s.main]?.tier??0);
      if(!improves&&fee>=5&&on.length<3)continue;
      const cost=Object.entries(ps.bonds).filter(([id,b])=>b.active&&!next[id]?.active).length;
      if(cost>1)continue;
      options.push({i,score:priority*3+5*Number(improves)-fee-4*cost,n,uid:p.uid,kind:'clear',old});
    }
  }
  return sorted(options,logits);
}

export function scoreInput(s,m,ps,cands,logits,i,q){
  const b=boardOf(ps),target=ps.bonds[s.main];
  const x=[m.round,ps.lp,ps.shop.level,ps.funds,ps.hand.filter(p=>!p).length,ps.deployCap,ps.deployCount,
    core(s,ps,[...b,...ps.hand]).length,core(s,ps,b).length,target?.layers??0,Number(!!target?.active),
    Math.max(0,...Object.values(ps.bonds).filter(v=>v.active).map(v=>v.layers??0)),
    Math.round(Math.max(-20,Math.min(20,logits[i]-logits[q.i]))*100)/100,
    ...['court','sargon','assist'].map(id=>Number(s.id===id)),
    ...['clear','field','offer','buy','protect','stack'].map(id=>Number(q.kind===id)),
    ...names.map(n=>Number(q.n===n))];
  assert.ok(cands[q.i]&&x.length===features.length&&x.every(Number.isFinite));
  return x;
}

function propose(s,m,ps,cands,logits,best,ctx,mode){
  const a=cands[best].act,r=m.round;
  if(ctx.pending){
    const {uid,n}=ctx.pending;
    ctx.pending=null;
    const i=cands.findIndex(({act})=>act.kind==='field'&&act.uid===uid);
    assert.ok(i>=0&&ps.deployCap>ps.deployCount&&ps.hand.some(p=>p?.uid===uid),'腾位后无法部署预定干员');
    return {i,uid,n,kind:'field',afterClear:true};
  }
  if(r<5||r>15||ps.lp<8||ctx.steps>=6)return null;
  const field=boardOf(ps),owned=[...field,...ps.hand.filter(chess)];
  const held=core(s,ps,owned),on=core(s,ps,field),n=card(ps,a);
  const drop=['sell','bench'].includes(a.kind);
  const last=drop&&s.core.includes(n)&&
    (a.kind==='bench'?field:owned).filter(p=>name(ps,p)===n).length===1;
  const priority=priorities(s);
  const committed=held.length>=2||held.includes(priority[0])||ps.bonds[s.main]?.active;
  if(mode==='careful'&&!committed)return null;
  if(a.kind==='offer'||['buy','refresh','end','level'].includes(a.kind)&&!ps.offers?.length){
    const old=piece(ps,a);
    const protectedBuy=chess(old)&&(s.core.includes(n)||ps.completesChessMerge(old.id));
    if(!protectedBuy&&r<=13&&ps.lp>=10&&ctx.purchases<2&&ps.hand.includes(null)){
      const picks=[];
      for(const [i,{act:b}] of cands.entries()){
        if(!['offer','buy'].includes(b.kind)||(b.kind==='offer')!==(a.kind==='offer'))continue;
        const q=piece(ps,b),k=name(ps,q);
        if(!priority.includes(k)||held.includes(k)||q.sold||ctx.sold.has(ps.gd.baseIdOf(q.id)))continue;
        if(mode==='careful'&&held.length===0&&priority.indexOf(k)>1)continue;
        if(b.kind==='buy'&&(ps.funds-ps.priceOf(q)<(held.length>=2?1:3)||
          a.kind==='level'&&ps.shop.level<5||a.kind==='buy'&&(!chess(old)||ps.priceOf(q)>ps.priceOf(old))))continue;
        picks.push({i,kind:b.kind,n:k,score:-priority.indexOf(k)});
      }
      const buy=sorted(picks,logits);
      if(buy)return buy;
    }
  }
  if(ps.offers?.length)return null;
  if(held.length>on.length&&ctx.steps<=4&&(last||['end','refresh','field','bench'].includes(a.kind))&&
    (committed||s.id==='court')){
    const pick=openSlot(s,ps,cands,logits,ctx);
    if(pick)return pick;
  }
  if(last&&committed&&ctx.saves<3){
    const options=[];
    for(const [i,{act:b}] of cands.entries()){
      if(b.kind==='end'||b.kind==='equip'||b.kind==='refresh'&&ps.shop.freeRefreshes>0||
        b.kind==='field'&&s.core.includes(card(ps,b)))options.push(i);
    }
    const i=options.sort((x,y)=>logits[y]-logits[x])[0];
    if(i!==undefined&&ps.deployCount>=Math.min(3,ps.deployCap))return {i,n,kind:'protect'};
  }
  if(mode!=='single'&&on.length>=2&&ctx.stack===0){
    const alt=lateProposal('stack',s,m,ps,cands,logits,best,ctx);
    if(alt)return {i:alt.i,n:card(ps,cands[alt.i].act),kind:'stack',reason:alt.reason};
  }
  return null;
}

export function sequence(s,variant,changes,rounds,model){
  const ctx={round:0,peakCore:0,formed:false,pending:null};
  let first=null,enabled=variant!=='base',step=0;
  const counters={clear:0,field:0,pairs:0,protect:0,stack:0,layout:0};
  const mode=variant==='learned'?model.mode:variant;
  function pick(m,ps,cands,logits,best){
    step++;
    if(ctx.round!==m.round){
      assert.equal(ctx.pending,null);
      Object.assign(ctx,{round:m.round,sold:new Set(),benched:new Set(),steps:0,swaps:0,saves:0,
        purchases:0,stack:0,biased:false});
    }
    const current=ctx.biased?best:desktopPick(s,ps,cands,best,ctx.sold);
    let i=current;
    const q=enabled?propose(s,m,ps,cands,logits,current,ctx,mode):null;
    if(q&&(q.i!==current||q.afterClear)){
      assert.ok(!['link','skipOffer'].includes(cands[q.i].act.kind));
      if(!first){
        first={step,r:m.round,x:scoreInput(s,m,ps,cands,logits,current,q),kind:q.kind,name:q.n};
        if(variant==='learned')enabled=rankScore(model,first.x)>threshold;
      }
      if(enabled){
        i=q.i;
        ctx.steps++;
        if(q.kind==='clear'){ctx.pending={uid:q.uid,n:q.n};ctx.swaps++;}
        if(q.afterClear)counters.pairs++;
        if(q.kind==='protect')ctx.saves++;
        if(q.kind==='stack')ctx.stack++;
        if(['buy','offer'].includes(q.kind))ctx.purchases++;
        if(Object.hasOwn(counters,q.kind))counters[q.kind]++;
        changes.push({r:m.round,step,kind:q.kind,name:q.n,uid:q.uid,old:q.old,
          from:cands[current].act.kind,to:cands[i].act.kind,afterClear:!!q.afterClear});
      }
    }
    const a=cands[i].act,p=piece(ps,a);
    if(a.kind==='sell'&&chess(p))ctx.sold.add(ps.gd.baseIdOf(p.id));
    if(a.kind==='bench')ctx.benched.add(a.uid);
    if(a.kind==='buy'&&i!==best)ctx.biased=true;
    return i;
  }
  function layout(m,ps){
    assert.equal(ctx.pending,null);
    const board=boardOf(ps),members=core(s,ps,board);
    const full=s.id==='court'&&members.length===4;
    if(full&&enabled&&first&&mode!=='single'){
      const p=arrangeCourt(ps,false,'凛御银灰');
      if(p.full&&p.behind==='凛御银灰'&&p.moves.length>0&&p.moves.length<=4){
        const result=arrangeCourt(ps,true,'凛御银灰');
        counters.layout+=result.moves.length;
      }
    }
    const formed=formation(s,ps,full?inspectCourt(ps):null),bond=ps.bonds[s.main];
    const uid=board.filter(p=>members.includes(name(ps,p))).map(p=>p.uid);
    const previous=rounds.at(-1);
    ctx.formed=formed;ctx.peakCore=Math.max(ctx.peakCore,members.length);
    const retained=previous?distinct(previous.uid,uid).length:0;
    const layers=bond?.active?bond.layers??0:0;
    rounds.push({r:m.round,lp:ps.lp,level:ps.shop.level,formed,members,uid,count:members.length,
      retained,target:layers,active:!!bond?.active,
      growth:previous?.active&&retained>0&&bond?.active?Math.max(0,layers-previous.target):0});
  }
  return {pick,layout,metrics:()=>({first,counters,peakCore:ctx.peakCore})};
}
