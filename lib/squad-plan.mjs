import assert from 'node:assert/strict';
import {computeBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {supply,draggable} from './squad-links.mjs';
import {commandPair} from './squad-command.mjs';
import {sequence,threshold} from './relay-sequence.mjs';
import {desktopPick} from './preset-policy.mjs';
import {formation} from './preset-formation.mjs';
import {rankScore} from './bond-ranker.mjs';
import {finishCourt} from './keepers-layout.mjs';

const chess=p=>p?.kind==='chess';
const name=(ps,p)=>chess(p)?ps.gd.chess(p.id).name:null;
const field=ps=>[...ps.board.values()].filter(chess);
const own=ps=>[...field(ps),...ps.hand.filter(chess)];
const piece=(ps,a)=>a.kind==='offer'?ps.offers[0].slots[a.idx]:a.kind==='buy'?ps.shop.slots[a.idx]:ps.find(a.uid)?.piece;
const roles=['佩佩','隐德来希','帕拉斯','凛御银灰','Mon3tr','阿米娅','折光','霍尔海雅','薇薇安娜','纯烬艾雅法拉','黑键'];
const actions=['protect','offer','buy','clear','aim'];
const never=['华法琳','隐德来希','帕拉斯','纯烬艾雅法拉','薇薇安娜','迷迭香','艾雅法拉','逻各斯','霍尔海雅','佩佩','空弦'];
export const features=['round','life','shop','funds','empty','cap','coreHeld','coreField','active','target','peak',
  'court','formed','elite','hpLost','diff','damage','survive','heal','lostTier','power','golden','members',
  ...actions,...roles,...roles.map(n=>'has'+n)];
export const tag='squad-onnx-v1';
const fixed=x=>Math.round(x*1000)/1000;
function input(s,m,ps,q,rounds){
  const owned=own(ps),board=field(ps),target=ps.bonds[s.main];
  const has=(n,a=owned)=>a.some(p=>name(ps,p)===n);
  const x=[m.round,ps.lp,ps.shop.level,ps.funds,ps.hand.filter(p=>!p).length,ps.deployCap,
    s.core.filter(n=>has(n)).length,s.core.filter(n=>has(n,board)).length,+!!target?.active,target?.layers??0,
    Math.max(0,...Object.values(ps.bonds).filter(b=>b.active).map(b=>b.layers??0)),+(s.id==='court'),
    +formation(s,ps),board.filter(p=>ps.gd.isGolden(p.id)).length,(rounds.at(-1)?.lp??ps.lp)-ps.lp,
    q.gap??0,q.damage??0,q.survive??0,q.heal??0,q.cost??0,q.power??0,+!!q.gold,target?.count??0,
    ...actions.map(a=>+(a===q.kind)),...roles.map(n=>+(q.n===n)),...roles.map(n=>+has(n))];
  assert.ok(x.length===features.length&&x.every(Number.isFinite));
  return x.map(fixed);
}

export function acceptable(a,b,completes){
  if(![b.total,b.dmg,b.surv,b.sRaw.heal,b.sRaw.tank].every(Number.isFinite))return false;
  if(b.pen>a.pen||b.sRaw.heal<a.sRaw.heal*.90||b.sRaw.tank<a.sRaw.tank*.84||
    b.sRaw.tank<a.sRaw.tank&&b.surv<a.surv)return false;
  return b.total>=a.total*(completes?.89:.94)&&b.dmg>=a.dmg*(completes?.85:.90)&&b.surv>=a.surv*.90;
}
function substitute(s,m,ps,score){
  const court=s.id==='court',free=ps.hand.lastIndexOf(null);
  // The first five entries of temp are permanent equipment slots.
  if(!ps.tempEmpty||ps.deployCount!==ps.deployCap)return;
  const pieces=field(ps),present=new Set(pieces.map(p=>name(ps,p)));
  const owners=new Set([...ps.board.values(),...ps.hand].filter(p=>p?.kind==='token').map(p=>p.ownerUid));
  if([...ps.board.keys()].some(k=>!draggable(...k.split(',').map(Number))))return;
  const active=Object.entries(ps.bonds).filter(([id,b])=>b.active&&!ps.gd.bond(id).noStack);
  const ranks=court?['佩佩','凛御银灰','阿米娅','Mon3tr','帕拉斯','隐德来希']:['纯烬艾雅法拉','薇薇安娜','折光','霍尔海雅'];
  const complete=court&&s.core.every(n=>own(ps).some(p=>name(ps,p)===n));
  if(free<0)return;
  const picks=ps.hand.filter(p=>ranks.includes(name(ps,p))&&!present.has(name(ps,p)));
  if(!picks.length)return;
  const wave=m.wave??m.bossGroupOf?.(ps)?.wave;
  const opts={round:m.round,bossId:m.bossId,breakdown:false,enemies:wave?.spawns?.reduce((n,y)=>n+(y.count||1),0)??0};
  const baseline=score(ps.gd,ps,opts);
  const ready=formation(s,ps);
  const choices=[];
  for(const p of picks){
    const n=name(ps,p),index=ranks.indexOf(n);
    if(court&&index>=2&&index<4&&!complete||index>=4&&complete)continue;
    if(!court&&ready&&index>2)continue;
    for(const [key,q] of ps.board){
      const old=name(ps,q);
      const duplicate=pieces.some(x=>x!==q&&name(ps,x)===old);
      if(!old||owners.has(q.uid)||q.items?.length||ps.gd.isGolden(q.id)||
          !duplicate&&((!complete&&never.includes(old))||s.core.includes(old)||['华法琳','纯烬艾雅法拉'].includes(old)))continue;
      const [row,col]=key.split(',').map(Number);
      if(!ps._legal(p,row,col)||owners.has(p.uid))continue;
      const dir=q.dir||'RIGHT';
      const board=new Map(ps.board).set(key,{...p,dir}),hand=ps.hand.slice();
      const indexInHand=hand.indexOf(p);
      hand[indexInHand]=null;hand[free]=q;
      const view=Object.create(ps);
      view.board=board;view.hand=hand;
      view.bonds=computeBonds(ps.gd,{board,hand,m,layers:ps.layers,bondCountBonus:ps.bondCountBonus});
      if(!view.bonds[s.main]?.active||ready&&!formation(s,view))continue;
      if(m.round===14&&ps.activatedLayers()>350&&view.activatedLayers()<=350)continue;
      const lost=active.filter(([id,b])=>!view.bonds[id]?.active||view.bonds[id].tier<b.tier);
      if(lost.some(([id,b])=>id===s.main||b.layers>=(complete?150:60)||!complete&&ps.gd.bond(id).isCore)||lost.length>1)continue;
      const improves=(!ready&&formation(s,view))||!ps.bonds[s.main]?.active;
      const after=score(ps.gd,view,opts);
      if(!acceptable(baseline,after,improves||complete)&&
          !(complete&&after.pen<=baseline.pen&&after.sRaw.heal>=baseline.sRaw.heal&&
            after.total>=baseline.total*.85&&after.surv>=baseline.surv*.88))continue;
      const power=after.total-baseline.total;
      choices.push({kind:'clear',n,old,uid:p.uid,out:q.uid,free,row,col,dir,power,cost:lost.length,
        damage:after.dmg-baseline.dmg,survive:after.surv-baseline.surv,heal:after.sRaw.heal-baseline.sRaw.heal,
        gold:ps.gd.isGolden(p.id),priority:20*Number(improves)-2*index-4*lost.length+power});
    }
  }
  return choices.sort((a,b)=>b.priority-a.priority)[0];
}
// If all four pieces are present, give the formation stage control before
// consuming another economy action. A sale of a duplicate is still legal.
export function settleCourt(ps,cands,logits,priorities,owned,a,turn){
  if(!['sell','bench'].includes(a.kind))return;
  const n=name(ps,piece(ps,a));
  if(!priorities.includes(n)||owned.filter(k=>k===n).length!==1)return;
  const fields=cands.map(({act:b},i)=>({b,i})).filter(({b})=>b.kind==='field')
    .sort((x,y)=>Number(priorities.includes(name(ps,piece(ps,y.b))))-
      Number(priorities.includes(name(ps,piece(ps,x.b))))||logits[y.i]-logits[x.i]);
  const end=cands.findIndex(c=>c.act.kind==='end');
  if(end<0||ps.offers?.length||!ps.tempEmpty)return;
  if(turn<145&&ps.funds>=4&&!fields.length)return;
  const i=fields.length&&turn<150?fields[0].i:end;
  return {kind:'protect',i,n};
}
// Give a newly deployed core one following economy cycle to contribute.
// The protection expires after that round, and cannot consume paid refreshes.
export function carry(ps,cands,logits,best,ctx,r){
  const intent=cands[best].act,keep=ctx.keep;
  if(!keep||keep.r!==r||keep.uid!==intent.uid||!['bench','sell'].includes(intent.kind)||
    ps.lp<14||!ps.tempEmpty||ps.offers?.length||ctx.steps>=7||ctx.turn>145||
    ps.find(keep.uid)?.area!=='board'||!ps.bonds[keep.main]?.active)return;
  const ok=a=>{
    if(a.kind==='end')return ps.deployCount===ps.deployCap&&ps.funds<4;
    if(a.kind==='refresh')return ps.shop.freeRefreshes>0&&!ps.shop.frozen;
    if(a.kind==='buy')return ps.hand.includes(null)&&
      !ctx.sold.has(ps.gd.baseIdOf(piece(ps,a).id));
    return ['equip','level','field'].includes(a.kind);
  };
  const i=cands.map((c,i)=>i).filter(i=>ok(cands[i].act)).sort((i,j)=>logits[j]-logits[i])[0];
  if(i!==undefined)return {i,kind:'protect',n:keep.n};
}
function econ(s,m,ps,cands,logits,best,ctx){
  const a=cands[best].act,court=s.id==='court',r=m.round;
  if(r<10||r>15||ps.lp<12)return;
  const held=carry(ps,cands,logits,best,ctx,r);
  if(held)return held;
  const owned=own(ps).map(p=>name(ps,p));
  const ready=formation(s,ps);
  const parts=s.core.filter(n=>owned.includes(n)).length;
  const priorities=court?['佩佩','凛御银灰','Mon3tr','阿米娅','帕拉斯','隐德来希']:['纯烬艾雅法拉','薇薇安娜','折光','霍尔海雅'];
  if(court&&parts===4){
    const q=settleCourt(ps,cands,logits,priorities,owned,a,ctx.steps>=9?150:ctx.turn);
    if(q)return q;
  }
  if(ctx.steps>=5||ctx.total>=20||ctx.turn>145)return;
  const layer=ps.bonds[s.main]?.active?ps.bonds[s.main].layers:0;
  const peak=Math.max(0,...Object.values(ps.bonds).filter(b=>b.active).map(b=>b.layers??0));
  const engine=owned.includes('隐德来希')&&layer>=160;
  const push=court&&layer>=24*(r-5)&&layer>=peak*(engine?.88:.97)&&ps.lp>=15;
  if(court&&!push)return;
  if(!court&&(ready&&r<14||!parts))return;
  if(a.kind==='offer'||a.kind==='buy'||a.kind==='refresh'||a.kind==='end'){
    if(r>14||ctx.purchases>=1||!ps.hand.includes(null)||!court&&ready)return;
    const offer=a.kind==='offer';
    const old=['offer','buy'].includes(a.kind)?piece(ps,a):null;
    if(old&&(!chess(old)||priorities.includes(name(ps,old))&&!owned.includes(name(ps,old))||ps.completesChessMerge(old.id)))return;
    const options=[];
    for(const [i,{act:b}] of cands.entries()){
      if(b.kind!==(offer?'offer':'buy')||i===best)continue;
      const p=piece(ps,b),n=name(ps,p),rank=priorities.indexOf(n);
      if(rank<0||p.sold||ctx.sold.has(ps.gd.baseIdOf(p.id))||owned.includes(n))continue;
      if(court&&(parts<3&&[1,2,3].includes(rank)||rank===1&&!owned.includes('佩佩')))continue;
      if(!court&&parts>=2&&n==='折光')continue;
      // Early paid purchases change the entire shop path. Prefer free
      // recruitment, and keep enough money to continue rolling before R12.
      if(court&&r<12&&rank<4&&!(rank===0&&ps.shop.level>=5&&
        (offer||ps.funds>=ps.priceOf(p)+4&&ps.lp>=17)))continue;
      if(!court&&!ps.bonds[s.main]?.active&&(ps.lp<20||r>12))continue;
      if(!court&&r>=13&&ps.bonds[s.main]?.active&&peak>300&&layer<peak*.6)continue;
      if(court&&offer&&rank!==4&&!(rank===0&&ps.shop.level>=5))continue;
      if(!court&&!ps.bonds[s.main]?.active&&!(ps.bonds[s.main]?.count>=2))continue;
      if(!offer&&!court&&(a.kind==='buy'&&ps.priceOf(p)>ps.priceOf(old)||ps.funds<ps.priceOf(p)+1))continue;
      options.push({i,n,rank,kind:b.kind});
    }
    const q=options.sort((a,b)=>a.rank-b.rank)[0];
    if(q)return q;
    return;
  }
  if(!['sell','bench'].includes(a.kind)||ps.offers?.length)return;
  const drop=piece(ps,a),n=name(ps,drop);
  if(!priorities.includes(n)||owned.filter(k=>k===n).length!==1)return;
  if(court){
    if(!['佩佩','凛御银灰','帕拉斯','隐德来希'].includes(n)||ps.funds>=4||
      r<12&&!['帕拉斯','隐德来希'].includes(n)||r<12&&!ps.hand.includes(null))return;
    if(ps.tempEmpty&&ps.deployCount===ps.deployCap&&ctx.steps>=3){
      const i=cands.findIndex(c=>c.act.kind==='end');
      if(i>=0)return {kind:'protect',n,i};
    }
  }else if(ready&&r===15||parts>2||ps.funds>=4||r<11||parts<2||!ps.bonds[s.main]?.active)return;
  const ok=b=>{
    if(b.kind==='link'||b.kind==='skipOffer')return false;
    if(b.kind==='bench'||b.kind==='sell'){
      const p=piece(ps,b);
      return court&&chess(p)&&!priorities.includes(name(ps,p))&&!never.includes(name(ps,p))&&
        !ps.gd.isGolden(p.id)&&!p.items?.length&&ps.find(b.uid).area==='hand';
    }
    if(b.kind==='end')return ps.deployCount===ps.deployCap&&(ps.funds<4||court&&parts>=3);
    if(b.kind==='refresh')return (ps.shop.freeRefreshes>0||court&&parts>=3&&ps.funds>4)&&!ps.shop.frozen;
    if(b.kind==='buy'&&ctx.sold.has(ps.gd.baseIdOf(piece(ps,b).id)))return false;
    return true;
  };
  const i=cands.map((_,i)=>i).filter(i=>ok(cands[i].act)).sort((i,j)=>logits[j]-logits[i])[0];
  if(i!==undefined)return {i,kind:'protect',n};
}
export function create(s,variant,changes,rounds,model,score){
  const logger=sequence(s,'base',[],rounds,null);
  const ctx={total:0},counters={clear:0,field:0,pairs:0,protect:0,layout:0,buy:0,offer:0,aim:0,swap:0};
  let first=null,enabled=variant!=='base',step=0;
  function allow(m,ps,q,base,candidate){
    if(!first){
      first={step,r:m.round,kind:q.kind,name:q.n,x:input(s,m,ps,q,rounds),
        command:commandPair(ps,q,base,candidate)};
      if(variant==='learned')enabled=rankScore(model,first.x)>threshold;
    }
    return enabled;
  }
  function pick(m,ps,cands,logits,best){
    step++;
    if(ctx.round!==m.round)Object.assign(ctx,{round:m.round,steps:0,turn:0,purchases:0,biased:false,sold:new Set()});
    ctx.turn++;
    const orig=ctx.biased?best:desktopPick(s,ps,cands,best,ctx.sold);
    let i=orig;
    const q=enabled&&econ(s,m,ps,cands,logits,orig,ctx);
    if(q){
      q.gap=Math.min(20,logits[orig]-logits[q.i]);
      if(allow(m,ps,q,cands[orig].act,cands[q.i].act)){
        i=q.i;ctx.steps++;ctx.total++;counters[q.kind]++;
        if(q.kind!=='protect')ctx.purchases++;
        changes.push({r:m.round,step,kind:q.kind,name:q.n,from:cands[orig].act.kind,to:cands[i].act.kind});
      }
    }
    const a=cands[i].act;
    if(a.kind==='buy'&&i!==best)ctx.biased=true;
    if(a.kind==='sell'){
      const p=piece(ps,a);
      if(chess(p))ctx.sold.add(ps.gd.baseIdOf(p.id));
    }
    return i;
  }
  function layout(m,ps){
    const court=s.id==='court';
    if(enabled&&m.round>=(court?11:9)&&ps.lp>=(court?14:12)){
      const peak=Math.max(0,...Object.values(ps.bonds).filter(b=>b.active).map(b=>b.layers??0));
      const layers=ps.bonds[s.main]?.active?ps.bonds[s.main].layers:0;
      const competing=peak>=155&&layers<.85*peak;
      const complete=s.id==='court'&&s.core.every(n=>own(ps).some(p=>name(ps,p)===n));
      for(let swaps=0;swaps<(complete?3:1);swaps++){
        const q=(complete||(!competing||!court&&peak<250)&&counters.pairs<2&&m.round<=14)
          &&substitute(s,m,ps,score);
        if(!q||!allow(m,ps,q))break;
        assert.ok(ps.move(q.out,{area:'hand',idx:q.free}).ok);
        assert.ok(ps.hand[q.free]?.uid===q.out&&ps.find(q.uid)?.area==='hand'&&ps.deployCount<ps.deployCap);
        changes.push({r:m.round,step:++step,...q,name:q.n,to:'bench'});
        assert.ok(ps.move(q.uid,{area:'board',row:q.row,col:q.col},q.dir).ok);
        assert.ok(ps.board.get(q.row+','+q.col)?.uid===q.uid&&ps.bonds[s.main]?.active);
        changes.push({r:m.round,step:++step,uid:q.uid,name:q.n,afterClear:true,to:'field',kind:'field'});
        counters.clear++;counters.field++;counters.pairs++;
        if(court&&s.core.includes(q.n))ctx.keep={r:m.round+1,uid:q.uid,n:q.n,main:s.main};
      }
      if(enabled&&ps.bonds[s.main]?.active&&!competing&&
        (court?m.round>=11||layers>=120&&ps.lp>=16:!!first&&m.round>=11&&!formation(s,ps))){
        const used=new Set();
        for(let i=0;i<2;i++){
          const a=supply(s,ps,m.round,used);
          if(!a||!allow(m,ps,a))break;
          used.add(a.uid);
          assert.ok(ps.move(a.uid,{area:'board',row:a.row,col:a.col},a.dir).ok);
          changes.push({r:m.round,step:++step,...a,name:a.n,to:'rotate'});counters.aim++;
          if(a.move)break;
        }
      }
      if(enabled&&first&&s.id==='court')counters.layout+=finishCourt(ps);
    }
    logger.layout(m,ps);
  }
  return {pick,layout,metrics:()=>({...logger.metrics(),first,counters})};
}
