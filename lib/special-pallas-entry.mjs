import {chess,name,ops,quartet} from './silver-line.mjs';

const pallas='帕拉斯',rose='迷迭香',aid='deputShip';

// A visible first copy, including a free reward, can start the line. Each
// intervention must use an already legal candidate. Only the private state
// survives between calls, and probing a choice never edits the parent log.
export function entryPick(r,m,ps,cands,logits,best,rec,state){
  if(r<7||r>12||ps.lp<13||![4,5].includes(ps.shop.level)||!m.bondPlayable(aid))return best;
  const b=ps.bonds[aid];
  if(!b||b.layers>500||Object.entries(ps.bonds).some(([k,v])=>
    k!==aid&&v.active&&!ps.gd.bond(k).noStack&&v.layers>=400&&v.layers>b.layers+80))return best;
  const from=cands[best].act.kind;
  const reward=!!ps.offers?.length;
  if(reward?!['offer','skipOffer'].includes(from):!['refresh','level','end'].includes(from))return best;
  const open=ps.hand.filter(p=>!p).length;
  if(!open)return best;
  const held=ps.allChess(),pieces=held.filter(p=>name(ps,p)===pallas);
  const elite=pieces.filter(p=>ps.gd.isGolden(p.id)).length;
  const hasRose=held.some(p=>name(ps,p)===rose);
  const field=ops(ps);
  if(elite>=2||quartet.every(n=>field.some(p=>name(ps,p)===n)))return best;
  const used=state.entryRound===r?state.entryActions:[];
  if(used.length>=2)return best;
  function commit(i,kind){
    if(i<0||i===best||used.includes(kind))return best;
    state.entryRound=r;
    state.entryActions=[...used,kind];
    return i;
  }
  const roll=ps.shop.freeRefreshes>0?0:ps.shop.refreshPrice??1;
  const slots=reward?ps.offers[0].slots:ps.shop.slots;
  const options=[];
  for(const [i,{act}] of cands.entries()){
    if(act.kind!==(reward?'offer':'buy'))continue;
    const p=slots?.[act.idx];
    if(!chess(p)||p.sold)continue;
    const n=name(ps,p),merge=ps.completesChessMerge(p.id);
    if(n!==pallas&&n!==rose){
      if(merge||i===best&&quartet.includes(n))return best;
      continue;
    }
    if(i===best)return best;
    if(n===rose&&!merge){
      if(hasRose)continue;
      if(!pieces.length&&!b.active&&!held.some(q=>['罗比菈塔','安哲拉'].includes(name(ps,q))))continue;
    }
    if(!pieces.length&&n===rose&&m.pool&&
        ![...m.pool.entries.keys()].some(id=>ps.gd.chess(id).name===pallas))continue;
    if(!merge&&open<2)continue;
    if(!reward){
      const price=ps.priceOf(p);
      // Don't sacrifice the move to tier five, even for a new core.
      const reserve=ps.shop.level===4?Math.max(0,ps.shop.upgradePrice):0;
      if(!(ps.funds>=price+reserve+(merge?0:roll)))continue;
    }
    options.push({i,score:2*Number(merge)+Number(n===pallas)});
  }
  const choice=options.sort((a,b)=>b.score-a.score||logits[b.i]-logits[a.i])[0];
  if(choice)return commit(choice.i,reward?'offer':'buy');
  // With a promoted copy but no spare, allow one roll for the next copy
  // instead of committing all funds to six. Both target cards cost four.
  if(!reward&&ps.shop.level===5&&r>=10&&elite===1&&pieces.length===1&&hasRose&&
     !ps.shop.frozen&&ps.funds>=roll+4&&['level','end'].includes(from)&&!state.entryRolled){
    const i=commit(cands.findIndex(c=>c.act.kind==='refresh'),'roll');
    if(i!==best)state.entryRolled=true;
    return i;
  }
  return best;
}
