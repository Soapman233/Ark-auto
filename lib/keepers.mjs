// Solo N20. The specialist accepts or rejects the entire sequence at the
// first difference from the desktop policy. Later rolls are never features.
import assert from 'node:assert/strict';
import {desktopPick} from './preset-policy.mjs';
import {formation} from './preset-formation.mjs';
import {sequence,openSlot,scoreInput,threshold} from './relay-sequence.mjs';
import {rankScore} from './bond-ranker.mjs';
import {finishCourt} from './keepers-layout.mjs';
import {lateProposal} from './lineup-late.mjs';

export const styles=['court','leithanien'];
export const specialist='keepers-v1';
const name=(ps,p)=>p?.kind==='chess'?ps.gd.chess(p.id).name:null;
const piece=(ps,a)=>a.kind==='buy'?ps.shop.slots[a.idx]:a.kind==='offer'?ps.offers[0]?.slots[a.idx]:
  a.uid!=null?ps.find(a.uid)?.piece:null;
const rank=s=>s.id==='court'?['佩佩','凛御银灰','Mon3tr','阿米娅']:s.core;
const order=(rows,logits)=>rows.sort((a,b)=>a.rank-b.rank||logits[b.i]-logits[a.i])[0];

function state(s,ps){
  const field=[...ps.board.values()].map(p=>name(ps,p)).filter(Boolean);
  const owned=[...field,...ps.hand.map(p=>name(ps,p)).filter(Boolean)];
  const held=s.core.filter(n=>owned.includes(n));
  return {field,owned,held,on:held.filter(n=>field.includes(n))};
}

// Only spend on a currently visible missing piece. Keep merges and avoid
// taking the last bench slot unless we can field it or finish the quartet.
function acquire(s,m,ps,cands,logits,a,ctx,t){
  const offer=a.kind==='offer',court=s.id==='court';
  if(!offer&&!['end','refresh','buy'].includes(a.kind))return;
  if(!offer&&ps.offers?.length||ctx.buys>=2||m.round>13||ps.lp<10)return;
  const old=piece(ps,a),room=ps.hand.filter(p=>!p).length;
  if(!room||old?.kind==='chess'&&(s.core.includes(name(ps,old))||ps.completesChessMerge(old.id)))return;
  if(!court&&formation(s,ps))return;
  const options=[];
  for(const [i,{act:b}] of cands.entries()){
    if(b.kind!==(offer?'offer':'buy'))continue;
    const p=piece(ps,b),n=name(ps,p),priority=rank(s).indexOf(n);
    if(priority<0||t.held.includes(n)||p.sold||ctx.sold.has(ps.gd.baseIdOf(p.id)))continue;
    if(!offer){
      const cost=ps.priceOf(p);
      if(cost<=0||cost>ps.funds||room===1&&ps.deployCount>=ps.deployCap&&t.held.length<3)continue;
      if(court&&ps.shop.level<5&&ps.funds-cost<ps.shop.upgradePrice)continue;
      if(!court&&(ps.funds-cost<2||!t.held.length&&!ps.bonds[s.main]?.active))continue;
      if(a.kind==='buy'&&(!name(ps,old)||!court&&ps.priceOf(old)<cost))continue;
    }
    options.push({i,kind:b.kind,n,rank:priority});
  }
  return order(options,logits);
}

// First experiment only. Never replace a blocked sale with another sale
// or a paid roll. The guarded trials also avoid buying and levelling.
export function preserve(ps,cands,logits,n,ctx){
  const choices=[];
  for(const [i,{act:a}] of cands.entries()){
    if(a.kind==='end'&&ps.deployCount>=Math.min(3,ps.deployCap))
      choices.push({i,rank:ctx.steps>=11||ps.funds<4?0:1});
    if(ctx.steps>=11)continue;
    if(a.kind==='buy'&&ps.funds>=4&&ps.hand.filter(p=>!p).length>=2){
      const p=piece(ps,a);
      if(name(ps,p)&&!p.sold&&!ctx.sold.has(ps.gd.baseIdOf(p.id))&&ps.priceOf(p)<=ps.funds)
        choices.push({i,rank:0});
    }
    if(a.kind==='equip'||a.kind==='refresh'&&ps.shop.freeRefreshes>0&&!ps.shop.frozen||
      a.kind==='field'&&!ctx.benched.has(a.uid)||a.kind==='level'&&ps.shop.level<5)
      choices.push({i,rank:0});
  }
  const q=order(choices,logits);
  return q&&{i:q.i,n,kind:'protect'};
}

// A short alternative to prolonged protection. Do not delay a level or
// spend money to keep a unit. Stop as soon as the intervention budget ends.
export function guardedPick(s,m,ps,cands,logits,best,ctx,t,last){
  if(m.round<7||m.round>15||ps.lp<9||ctx.turn>=155||ctx.total>=5||
    ctx.steps>=3||ctx.start&&m.round>ctx.start+2)return;
  const a=cands[best].act,court=s.id==='court';
  if(a.kind==='offer'){
    if(!court||t.held.length<(ctx.once?1:2)||ctx.total||m.round>12)return;
    const old=piece(ps,a);
    if(!name(ps,old)||t.owned.includes(name(ps,old)))return;
    const offer=acquire(s,m,ps,cands,logits,a,ctx,t);
    if(t.held.length===1&&!(t.held.includes('佩佩')&&offer?.n==='凛御银灰'||
      t.held.includes('凛御银灰')&&offer?.n==='佩佩'))return;
    return offer;
  }
  if(ps.offers?.length)return;
  const active=!!ps.bonds[s.main]?.active;
  if(!active&&t.held.length<2)return;
  const done=!court&&formation(s,ps);
  if(!done&&t.held.length>t.on.length&&ctx.total<=3&&ctx.steps<=1&&
     (last||a.kind==='end'||a.kind==='refresh')){
    const q=openSlot(s,ps,cands,logits,ctx);
    if(q&&q.i!==best&&(!last||q.n===last)&&
      (q.kind==='field'||ctx.freed===0&&m.round<=13&&ps.lp>=11))return q;
  }
  if(last&&t.held.length>=2&&ctx.saves<2&&
     (!ctx.once||!ctx.protected.size&&active&&(done||t.held.length>=3||['佩佩','凛御银灰'].includes(last)))){
    const opts=[];
    for(const [i,{act:b}] of cands.entries()){
      if(b.kind==='equip'||b.kind==='refresh'&&ps.shop.freeRefreshes>0&&!ps.shop.frozen||
        b.kind==='end'&&ps.funds<3&&ps.deployCount===ps.deployCap)opts.push({i,rank:0});
    }
    const q=order(opts,logits);
    if(q)return {i:q.i,n:last,kind:'protect'};
  }
  if(active&&ctx.stack===0&&(a.kind==='end'||a.kind==='refresh')){
    const q=lateProposal('stack',s,m,ps,cands,logits,best,ctx);
    if(q&&q.i!==best&&['field','equip'].includes(cands[q.i].act.kind))
      return {i:q.i,n:name(ps,piece(ps,cands[q.i].act)),kind:'stack'};
  }
}

function propose(s,m,ps,cands,logits,best,ctx,t,last){
  if(ctx.pending){
    const {uid,n}=ctx.pending;
    const i=cands.findIndex(({act})=>act.kind==='field'&&act.uid===uid);
    assert.ok(i>=0&&ps.deployCount<ps.deployCap&&ps.hand.some(p=>p?.uid===uid),'腾位后预定干员不能上场');
    return {i,uid,n,kind:'field',afterClear:true};
  }
  if(ctx.guarded)return guardedPick(s,m,ps,cands,logits,best,ctx,t,last);
  if(m.round<5||m.round>15||ps.lp<8||ctx.steps>=12||ctx.turn>=155)return;
  const a=cands[best].act,court=s.id==='court';
  const buy=ctx.steps<10&&acquire(s,m,ps,cands,logits,a,ctx,t);
  if(buy)return buy;
  if(a.kind==='offer'||a.kind==='skipOffer')return;
  const committed=court?t.held.length>=1:t.held.length>=2||ps.bonds[s.main]?.active;
  if(!committed)return;
  const done=!court&&formation(s,ps);
  if(!ps.offers?.length&&!done&&t.held.length>t.on.length&&ctx.steps<10&&
    (last||a.kind==='end'||a.kind==='refresh')){
    const q=openSlot(s,ps,cands,logits,ctx);
    if(q&&q.i!==best)return q;
  }
  if(last&&(court||done||t.held.length>=2)){
    return preserve(ps,cands,logits,last,ctx);
  }
}

export function keepers(s,variant,changes,rounds,model,guarded=false,once=false){
  assert.ok(styles.includes(s.id)&&['base','full','learned'].includes(variant));
  if(variant==='learned'){
    assert.equal(model.specialist,specialist);
    assert.deepEqual(model.supportedStyles,styles);
    assert.equal(model.threshold,threshold);
    assert.equal(model.guarded??false,guarded);
    assert.equal(model.once??false,once);
  }
  const logger=sequence(s,'base',[],rounds,null);
  const ctx={pending:null,guarded,once,total:0,freed:0,stack:0,protected:new Set()};
  const counters={clear:0,field:0,pairs:0,protect:0,stack:0,layout:0,buy:0,offer:0};
  const drops=[];
  let first=null,enabled=variant!=='base',step=0;
  function pick(m,ps,cands,logits,best){
    if(ctx.round!==m.round){
      assert.equal(ctx.pending,null);
      Object.assign(ctx,{round:m.round,turn:0,sold:new Set(),benched:new Set(),swaps:0,buys:0,
        biased:false,steps:0,saves:0});
    }
    step++;ctx.turn++;
    const current=ctx.biased?best:desktopPick(s,ps,cands,best,ctx.sold);
    const t=state(s,ps);
    function lastCopy(a){
      if(!['sell','bench'].includes(a.kind))return null;
      const p=piece(ps,a),n=name(ps,p);
      if(!s.core.includes(n))return null;
      const pool=a.kind==='sell'?t.owned:t.field;
      return pool.filter(x=>x===n).length===1?n:null;
    }
    const q=enabled&&propose(s,m,ps,cands,logits,current,ctx,t,lastCopy(cands[current].act));
    let i=current;
    if(q&&(q.i!==current||q.afterClear)){
      if(!first){
        first={step,r:m.round,x:scoreInput(s,m,ps,cands,logits,current,q),kind:q.kind,name:q.n};
        if(variant==='learned')enabled=rankScore(model,first.x)>threshold;
      }
      if(enabled){
        i=q.i;
        ctx.start??=m.round;
        ctx.total++;
        if(q.kind==='stack')ctx.stack++;
        if(q.kind==='clear'){ctx.pending={uid:q.uid,n:q.n};ctx.swaps++;ctx.freed++;}
        if(q.afterClear){ctx.pending=null;counters.pairs++;}
        if(q.kind==='protect'){ctx.saves++;ctx.protected.add(q.n);}
        if(q.kind==='buy'||q.kind==='offer')ctx.buys++;
        counters[q.kind]++;ctx.steps++;
        changes.push({r:m.round,step,kind:q.kind,name:q.n,uid:q.uid,old:q.old,
          from:cands[current].act.kind,to:cands[i].act.kind,afterClear:!!q.afterClear});
      }
    }
    const a=cands[i].act,p=piece(ps,a),loss=lastCopy(a);
    if(loss)drops.push({r:m.round,step,kind:a.kind,name:loss,area:ps.find(a.uid).area});
    if(a.kind==='sell'&&name(ps,p))ctx.sold.add(ps.gd.baseIdOf(p.id));
    if(a.kind==='bench')ctx.benched.add(a.uid);
    if(a.kind==='buy'&&i!==best)ctx.biased=true;
    return i;
  }
  function layout(m,ps){
    assert.equal(ctx.pending,null);
    const {held,on}=state(s,ps);
    if(enabled&&first&&s.id==='court'&&on.length===4&&ps.bonds[s.main]?.active)
      counters.layout+=finishCourt(ps);
    logger.layout(m,ps);
    rounds.at(-1).held=held;
  }
  return {pick,layout,metrics:()=>({...logger.metrics(),first,counters,drops})};
}
