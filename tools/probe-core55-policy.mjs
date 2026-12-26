// Purely offline candidate policy. Never reads hidden shop slots or other seats.
// Named units persist across rounds by screen name, not by the simulator's UID.
import assert from 'node:assert/strict';
import {arrangeCourt} from '../lib/court-layout.mjs';
const chess=p=>p?.kind==='chess';
const name=(ps,p)=>chess(p)?ps.gd.chess(p.id).name:null;
const piece=(ps,a)=>a.kind==='buy'?ps.shop.slots[a.idx]:a.kind==='offer'?ps.offers[0]?.slots[a.idx]:
  a.uid!=null?ps.find(a.uid)?.piece:null;
const swift=(ps,p)=>chess(p)&&ps.gd.chess(p.id).bonds.includes('swiftShip');
const has=(ps,p,b)=>chess(p)&&ps.gd.chess(p.id).bonds.includes(b);
const board=ps=>[...ps.board.values()].filter(chess);
const core=(s,ps,units)=>s.core.filter(n=>units.some(u=>name(ps,u)===n));
export const targeted=['sargon','court'];
export function rank(s,ps,p,held){
  if(!chess(p)||held.some(u=>name(ps,u)===name(ps,p)))return 0;
  const n=name(ps,p), owned=core(s,ps,held);
  if(s.id==='court')return ({'佩佩':13,'凛御银灰':12,'Mon3tr':10,'阿米娅':10})[n]||0;
  if(s.id!=='sargon')return 0;
  const firing=owned.some(k=>['佩佩','鸿雪'].includes(k));
  if(n==='卡涅利安')return 14;
  if((n==='佩佩'||n==='鸿雪')&&!firing)return 13;
  if(s.core.includes(n)&&held.filter(u=>has(ps,u,s.main)).length<3)return 10;
  if(owned.length>=2&&swift(ps,p)&&held.filter(u=>swift(ps,u)).length<2)return 8;
  if(owned.length>=2&&has(ps,p,s.main)&&held.filter(u=>has(ps,u,s.main)).length<3)return 7;
  return 0;
}
function legalAfter(ps,incoming,drop){
  const view=Object.create(ps);
  view.board=new Map(ps.board);
  if(!view.board.delete(ps.find(drop.uid).key))return false;
  for(let r=9;r<=12;r++)for(let c=2;c<=10;c++){
    if(!view.board.has(r+','+c)&&view._legal(incoming,r,c))return true;
  }
  return false;
}
export function policy(s,variant){
  const events=[],snapshots=[];
  let r=0,swaps=0,acquired=0,changes=0,pending=null;
  const enabled=variant!=='base';
  function pick(ps,round,cs,logits,i,left,reserve,stop,sold,benched,step){
    if(round!==r){
      assert.equal(pending,null);
      r=round;swaps=acquired=changes=0;
    }
    const a=cs[i].act;
    const field=board(ps),held=field.concat(ps.hand.filter(chess));
    const old=piece(ps,a);
    const ok=(cost)=>left>=reserve+Math.max(7,cost);
    let j=i,why='base',target;
    const select=(k,reason,p)=>{j=k;why=reason;target=p;};
    const legal=cs.map(({act:b},k)=>({b,k,p:piece(ps,b)}));
    const best=rows=>rows.sort((x,y)=>(y.score||0)-(x.score||0)||logits[y.k]-logits[x.k])[0];
    if(pending){
      assert.equal(stop,null);
      assert.ok(ps.deployCount<ps.deployCap&&ps.hand.some(p=>p?.uid===pending.uid)&&ok(7));
      const q=legal.find(({b})=>b.kind==='field'&&b.uid===pending.uid);
      assert.ok(q,'pending deployment disappeared');
      select(q.k,'pair',pending);pending=null;
    }else if(enabled&&targeted.includes(s.id)&&stop===null&&r>=7&&r<=15&&
        ps.lp>=8&&changes<9&&ps.deployCount>0&&ps.tempEmpty&&ok(7)){
      const drop=['sell','bench'].includes(a.kind);
      const protect=drop&&rank(s,ps,old,held.filter(u=>u!==old));
      const want=rank(s,ps,old,held);
      const offer=a.kind==='offer';
      if((offer||!ps.offers?.length&&['refresh','end','buy'].includes(a.kind))&&
          (!old||chess(old)&&!want&&!ps.completesChessMerge(old.id))&&
          r<15&&ps.hand.includes(null)&&acquired<1&&ok(offer?27:19.1)){
        const options=[];
        for(const {b,k,p} of legal){
          if(b.kind!==(offer?'offer':'buy'))continue;
          const score=rank(s,ps,p,held);
          if(!score||p.sold||sold.has(ps.gd.baseIdOf(p.id)))continue;
          if(!offer&&(!Number.isInteger(ps.priceOf(p))||ps.priceOf(p)<=0||ps.funds-ps.priceOf(p)<2))continue;
          options.push({k,p,score});
        }
        const q=best(options);
        if(q){select(q.k,'recruit',q.p);acquired++;}
      }
      if(j===i&&!ps.offers?.length&&(protect||['end','refresh','field'].includes(a.kind))){
        const options=[];
        for(const p of ps.hand){
          const score=rank(s,ps,p,field);
          if(!score||benched.includes(p.uid))continue;
          const free=legal.find(({b})=>b.kind==='field'&&b.uid===p.uid);
          if(free)options.push({k:free.k,p,score,clear:false});
          if(free||!ok(10.5)||swaps||r<10||!ps.hand.includes(null)||ps.deployCount!==ps.deployCap)continue;
          const owners=new Set([...ps.board.values()].filter(u=>u.kind==='token').map(u=>u.ownerUid));
          for(const {b,k,p:out} of legal){
            if(b.kind!=='bench'||!chess(out)||owners.has(out.uid)||ps.gd.isGolden(out.id)||out.items?.length||
              s.core.includes(name(ps,out))||ps.gd.chess(out.id).tier>5)continue;
            const lost=ps.gd.chess(out.id).bonds.filter(id=>!has(ps,p,id)&&ps.bonds[id]?.active&&
              ps.gd.bond(id).thresholds?.includes(ps.bonds[id].count));
            if(lost.some(id=>id===s.main||s.id==='sargon'&&id==='swiftShip'||ps.bonds[id].layers>=100))continue;
            if(!legalAfter(ps,p,out))continue;
            options.push({k,p,score:score-ps.gd.chess(out.id).tier/3-lost.length*1.5,clear:true});
          }
        }
        const q=best(options);
        if(q){
          if(q.clear){swaps++;pending=q.p;}
          select(q.k,q.clear?'clear':'field',q.p);
        }
      }
      if(j===i&&protect&&!ps.offers?.length){
        const q=best(legal.filter(({b,p})=>
          b.kind==='end'&&ps.deployCount===ps.deployCap||
          b.kind==='field'&&rank(s,ps,p,field)>0||b.kind==='equip'||b.kind==='level'||
          b.kind==='refresh'&&ps.shop.freeRefreshes>0&&!ps.shop.frozen||
          b.kind==='buy'&&chess(p)&&ok(12.1)&&!sold.has(ps.gd.baseIdOf(p.id))&&
            (ps.completesChessMerge(p.id)||rank(s,ps,p,held)>0)));
        if(q)select(q.k,'retain',old);
      }
    }
    const action=cs[j].act,n=name(ps,piece(ps,action));
    if(i!==j)changes++;
    if(i!==j||why==='pair'||(s.core.includes(n)&&['sell','field','buy','offer','bench'].includes(action.kind)))
      events.push({round,step,why,original:a.kind,was:name(ps,old),chosen:action.kind,n,target:name(ps,target),changed:i!==j,
        lp:ps.lp,funds:ps.funds,cap:ps.deployCap,count:ps.deployCount,left:+left.toFixed(3),reserve,cutoff:stop!==null});
    return j;
  }
  function layout(ps,left,reserve){
    assert.equal(pending,null);
    const on=core(s,ps,board(ps)),hand=core(s,ps,ps.hand);
    let moves=[];
    if(enabled&&s.id==='court'&&on.length===4&&ps.bonds[s.main]?.active&&left>=reserve+3.5){
      const plan=arrangeCourt(ps,false,'凛御银灰');
      if(plan.full&&plan.behind==='凛御银灰'&&plan.moves.length>0&&left>=reserve+3.5*plan.moves.length)
        moves=arrangeCourt(ps,true,'凛御银灰').moves;
    }
    snapshots.push({r,on,hand,moves,main:ps.bonds[s.main]?.count,swift:ps.bonds.swiftShip?.count,
      left:+(left-3.5*moves.length).toFixed(3),reserve});
  }
  return {pick,layout,events,snapshots};
}
