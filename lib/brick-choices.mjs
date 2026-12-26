import {computeBonds,pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {chess,name,ops,quartet} from './silver-line.mjs';

// All predictions are conditional on the current visible pieces. Never call
// buy/move/sell here: the same probe also runs in the untouched control game.
function preview(ps,board,hand){
  return computeBonds(ps.gd,{m:ps.m,board,hand,layers:ps.layers,bondCountBonus:ps.bondCountBonus});
}
function tile(ps,p){
  // Same search area as the economy adapter's FIELD candidate.
  for(let r=9;r<=12;r++)for(let c=2;c<=10;c++){
    const k=r+','+c;
    if(!ps.board.has(k)&&ps._legal(p,r,c))return k;
  }
}
const bounded=n=>Math.max(0,Math.min(10,n));

function protection(ps,act,cands,logits,before,field,amount){
  const loc=ps.find(act.uid);
  if(!chess(loc?.piece)||!['board','hand'].includes(loc.area))return [];
  const p=loc.piece,card=name(ps,p),board=new Map(ps.board),hand=ps.hand.slice();
  if(loc.area==='board'){
    board.delete(loc.key);
    if(act.kind==='bench'){
      const slot=hand.findIndex(q=>!q);
      if(slot<0)return [];
      hand[slot]=p;
    }
  }else{
    const slot=hand.indexOf(p);
    if(slot<0||act.kind!=='sell')return [];
    hand[slot]=null;
  }
  const after=preview(ps,board,hand);
  const lost=Object.keys(before).filter(k=>before[k].active&&!ps.gd.bond(k).noStack&&after[k].tier<before[k].tier);
  const live=field.filter(q=>q!==p);
  const court=loc.area==='board'&&quartet.includes(card)&&!live.some(q=>name(ps,q)===card)&&
    quartet.every(n=>field.some(q=>name(ps,q)===n))&&before.skillfulShip?.active;
  const pair=loc.area==='board'&&card==='帕拉斯'&&ps.gd.isGolden(p.id)&&
    live.filter(q=>name(ps,q)===card&&ps.gd.isGolden(q.id)).length===1&&before.deputShip?.active;
  const focus=court?'skillfulShip':pair?'deputShip':null;
  const ranked=lost.map(k=>({...amount(k),off:!after[k].active}));
  ranked.sort((a,b)=>b.layers-a.layers||Number(b.off)-Number(a.off)||b.gain-a.gain);
  if(!focus&&!ranked.some(x=>x.layers>=(x.off?65:160))&&lost.length<2)return [];
  // These four actions cannot sell/merge or demote anyone. Do not pick
  // bench again as a substitute sale or make repeated buy/sell loops.
  let i=-1;
  for(const [j,{act:a}] of cands.entries()){
    if(!['end','link','level','refresh'].includes(a.kind))continue;
    if(a.kind==='refresh'&&(ps.shop.frozen||ps.funds<(ps.shop.freeRefreshes>0?0:ps.shop.refreshPrice??1)))continue;
    if(a.kind==='level'&&ps.funds<Math.max(0,ps.shop.upgradePrice))continue;
    if(i<0||logits[j]>logits[i])i=j;
  }
  if(i<0)return [];
  const {target,layers,gain}=focus?amount(focus):ranked[0];
  return [{kind:'protect',i,card,target,layers,gain,opened:[],saved:ranked.map(x=>x.target),
    score:bounded(2+lost.length+Math.min(4,layers/100)+Number(!!focus)*3)}];
}

export function choices(r,m,ps,cands,logits,best,rec){
  if(r<4||r>15||ps.lp<10||ps.offers?.length)return [];
  const act=cands[best].act,remove=act.kind==='sell'||act.kind==='bench';
  if(!remove&&!['refresh','end','level'].includes(act.kind))return [];
  const before=ps.bonds,field=ops(ps),gd=ps.gd,last=m.arkLastRound;
  const amount=k=>{
    const target=gd.bond(k).name;
    const gain=Math.max(0,(last?.bonds[target]??0)-(last?.before?.bonds[target]??0));
    return {target,layers:before[k].layers,gain};
  };
  if(remove)return protection(ps,act,cands,logits,before,field,amount);
  if(ps.shop.level<3||ps.lp<12||quartet.every(n=>field.some(p=>name(ps,p)===n)))return [];
  const empty=ps.hand.filter(p=>!p).length,free=ps.deployCount<ps.deployCap;
  const active=Object.keys(before).filter(k=>before[k].active);
  const safe=after=>active.every(k=>after[k].tier>=before[k].tier);
  const owned=new Set([...field,...ps.hand,...(ps.temp??[])].filter(chess).map(q=>gd.baseIdOf(q.id)));
  const benchable=new Set(cands.filter(c=>c.act.kind==='bench').map(c=>c.act.uid));
  const out=[];
  for(const [i,{act:a}] of cands.entries()){
    const buy=a.kind==='buy';
    if(!buy&&a.kind!=='field')continue;
    const p=buy?ps.shop.slots[a.idx]:ps.hand.find(q=>q?.uid===a.uid);
    if(!chess(p)||p.sold)continue;
    if(buy){
      if(empty<2||owned.has(gd.baseIdOf(p.id))||r>14||m.chessExcluded?.(gd.chess(p.id)))continue;
      const price=ps.priceOf(p),roll=ps.shop.freeRefreshes>0?0:ps.shop.refreshPrice??1;
      const reserve=act.kind==='level'?Math.max(0,ps.shop.upgradePrice):roll;
      if(!(ps.funds>=price+reserve))continue;
    }else if(!free)continue;
    const ids=pieceBonds(gd,p,ps.m?.rules).filter(k=>before[k]&&!gd.bond(k).noStack);
    if(!ids.some(k=>!before[k].active&&before[k].count>0))continue;
    const hand=buy?ps.hand.slice():ps.hand.map(q=>q===p?null:q);
    let after;
    if(free){
      const key=tile(ps,p);
      if(!key)continue;
      after=preview(ps,new Map(ps.board).set(key,p),hand);
      if(!safe(after))continue;
    }else{
      // BUY only adds a card to the hand. When full, require an actual
      // bench candidate and a legal, lossless follow-up before valuing it.
      for(const [key,q] of ps.board){
        if(!chess(q)||!benchable.has(q.uid)||q.items?.length||gd.isGolden(q.id)||
           quartet.includes(name(ps,q))||gd.chess(q.id).tier>3||!ps._legal(p,...key.split(',').map(Number)))continue;
        const next=hand.slice();
        next[next.findIndex(v=>!v)]=q;
        const trial=preview(ps,new Map(ps.board).set(key,p),next);
        if(safe(trial)&&ids.some(k=>!before[k].active&&trial[k].active)){after=trial;break;}
      }
      if(!after)continue;
    }
    const opened=ids.filter(k=>!before[k].active&&after[k].active&&m.bondPlayable(k)).map(amount);
    if(!opened.length)continue;
    opened.sort((a,b)=>b.layers-a.layers||b.gain-a.gain);
    const {target,layers,gain}=opened[0];
    // One fresh connection is useful when the same operator also supports
    // an established line. In the last rounds prioritize restoring stacks.
    const support=ids.some(k=>before[k].active&&after[k].count>before[k].count&&before[k].layers>=40);
    if(opened.length===1&&!support&&layers<40||r>=14&&layers<150)continue;
    out.push({kind:'bridge',i,card:name(ps,p),target,layers,gain,opened:opened.map(o=>o.target),saved:[],
      score:bounded(2*opened.length+Number(support)+Number(!buy)+Math.min(4,layers/100)+Math.min(1,gain/40))});
  }
  return out.sort((a,b)=>b.score-a.score||logits[b.i]-logits[a.i]);
}
