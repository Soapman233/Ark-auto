import assert from 'node:assert/strict';
import {DIRS,frontOf} from '../.runtime/engine/server/sim/dir.js';

const silver='凛御银灰',pepe='佩佩',rabbit='阿米娅',mon='Mon3tr';
const quartet=[pepe,rabbit,mon,silver];
const chess=p=>p?.kind==='chess';
const name=(ps,p)=>ps.gd.chess(p.id).name;
const ops=ps=>[...ps.board.values()].filter(chess);
const own=ps=>[...ops(ps),...ps.hand.filter(chess)];
const loc=(ps,p)=>ps.find(p.uid).key;
function move(ps,p,key,dir,log){
  const [row,col]=key.split(',').map(Number);
  const from=ps.find(p.uid);
  if(from.key===key && (p.dir||'RIGHT')===dir)return;
  const was=ps.board.get(key);
  assert.ok(ps._legal(p,row,col));
  const result=ps.move(p.uid,{area:'board',row,col},dir);
  assert.ok(result.ok && ps.board.get(key)?.uid===p.uid);
  log.push([name(ps,p),from.key??from.area,key,dir,was&&was!==p?name(ps,was):null]);
}

function field(ps,plan,log){
  const priority=[...quartet,...(plan.stacks?['隐德来希','帕拉斯']:[]),...(plan.cloud?['云迹']:[])];
  for(const n of priority){
    const board=ops(ps);
    if(board.some(p=>name(ps,p)===n))continue;
    const p=ps.hand.find(q=>chess(q)&&name(ps,q)===n);
    if(!p)continue;
    const cost=q=>q.items.length*8+Number(ps.gd.isGolden(q.id))*5+ps.gd.chess(q.id).tier+
      (['迷迭香','霍尔海雅','逻各斯'].includes(name(ps,q))?7:0);
    const q=board.filter(q=>!priority.includes(name(ps,q)) && ps._legal(p,...loc(ps,q).split(',').map(Number)))
      .sort((a,b)=>cost(a)-cost(b))[0];
    if(q)move(ps,p,loc(ps,q),q.dir||'RIGHT',log);
  }
}

function aimPallas(ps,log){
  for(const p of ops(ps).filter(p=>name(ps,p)==='帕拉斯')){
    const choices=[];
    for(const q of ops(ps)){
      if(p===q || !ps.gd.chess(q.id).bonds.includes('skillfulShip'))continue;
      const [r,c]=loc(ps,q).split(',').map(Number);
      for(const d of DIRS){
        const [row,col]=frontOf(r,c,d,-1),key=[row,col].join(',');
        if((ps.board.has(key)&&ps.board.get(key)!==p)||!ps._legal(p,row,col))continue;
        const score=10*Number(loc(ps,p)===key)+Number(p.dir===d)+Number(name(ps,q)==='隐德来希');
        choices.push({key,d,score});
      }
    }
    const target=choices.sort((a,b)=>b.score-a.score)[0];
    if(target)move(ps,p,target.key,target.d,log);
  }
}

// Keep the placement network's other operators intact. Enumerate only
// accessible, empty squares or a unit's own tile and respect token room.
function align(ps,log,preferRight,focus,pathScore=null){
  const [p,a,m,s]=quartet.map(n=>ops(ps).find(q=>name(ps,q)===n));
  if(!p||!a||!m||!s)return false;
  const legal=(unit,key,dir)=>{
    const occ=ps.board.get(key);
    return (!occ || occ===unit) && ps._legal(unit,...key.split(',').map(Number)) &&
      (occ!==unit || unit.dir===dir || ps._roomForOutOfRange(unit,key,dir));
  };
  const choices=[];
  for(const key of ps.deployMap().keys()){
    const [r,c]=key.split(',').map(Number);
    const sides=DIRS.map(dir=>[frontOf(r,c,dir,-1).join(','),dir]);
    for(const [sk,d] of sides){
      if(!legal(p,key,d)||!legal(s,sk,d))continue;
      for(const [ak,ad] of sides){
        if(ak===sk||!legal(a,ak,ad))continue;
        for(const dr of [-1,0,1])for(const dc of [-1,0,1]){
          const mk=[r+dr,c+dc].join(',');
          if(mk===key||mk===sk||mk===ak||!legal(m,mk,m.dir||'RIGHT'))continue;
          const steps=[[p,key,d],[s,sk,d],[a,ak,ad],[m,mk,m.dir||'RIGHT']];
          const score=(pathScore?.(key,d)??0)+20*Number(loc(ps,p)===key)+steps.filter(([u,k])=>loc(ps,u)===k).length+
            (preferRight?30*Number(d==='RIGHT'):4*Number(p.dir===d))-
            (focus?40*(Math.abs(r-focus[0])+Math.abs(c-focus[1])):0);
          choices.push({steps,score});
        }
      }
    }
  }
  const best=choices.sort((a,b)=>b.score-a.score)[0];
  if(!best)return false;
  for(const [u,k,d] of best.steps)move(ps,u,k,d,log);
  return true;
}

function choose(ps,cands,logits,best,plan,record){
  const relevant=[...quartet,...(plan.stacks?['隐德来希','帕拉斯']:[])];
  const isLast=({act})=>{
    if(act.kind!=='sell')return false;
    const p=ps.find(act.uid)?.piece;
    if(!chess(p))return false;
    const n=name(ps,p);
    return relevant.includes(n)&&!own(ps).some(q=>q.uid!==p.uid&&name(ps,q)===n);
  };
  for(const n of relevant){
    const present=own(ps).filter(q=>name(ps,q)===n);
    if(present.length && (!plan.merge || ![pepe,rabbit].includes(n)||present.some(q=>ps.gd.isGolden(q.id))))continue;
    const i=cands.findIndex(({act})=>{
      const p=act.kind==='offer'?ps.offers[0].slots[act.idx]:act.kind==='buy'?ps.shop.slots[act.idx]:null;
      return chess(p)&&name(ps,p)===n;
    });
    if(i>=0){record.picks.push([cands[i].act.kind,n]);return i;}
  }
  if(isLast(cands[best]))return cands.map((_,i)=>i).sort((a,b)=>logits[b]-logits[a]).find(i=>!isLast(cands[i]))??best;
  return best;
}

function finalPick(ps,cands,logits,best,plan,rec){
  if(plan.finish==='buy'){
    const i=cands.findIndex(({act})=>{
      const p=act.kind==='offer'?ps.offers[0].slots[act.idx]:act.kind==='buy'?ps.shop.slots[act.idx]:null;
      return chess(p)&&['仇白','霜叶'].includes(name(ps,p));
    });
    if(i>=0){rec.picks.push(['灵巧',cands[i].act.kind]);return i;}
    return best;
  }
  if(plan.finish==='field'){
    const sale=({act})=>{
      if(act.kind!=='sell')return false;
      const p=ps.find(act.uid)?.piece;
      return chess(p)&&name(ps,p)==='隐德来希';
    };
    if(sale(cands[best]))return cands.map((_,i)=>i).sort((a,b)=>logits[b]-logits[a]).find(i=>!sale(cands[i]))??best;
    return best;
  }
  return choose(ps,cands,logits,best,plan,rec);
}

export {quartet,silver,pepe,rabbit,mon,ops,own,chess,name,move,loc,choose,field,align,aimPallas,finalPick};
