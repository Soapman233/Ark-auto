// One counterfactual at the visible reward page. No deployment, reroll or paid
// purchase is introduced. Retain the original ranking among eligible choices.
const bond='kjeragShip';
const validCard=q=>q && typeof q.name==='string' && q.name.length && Array.isArray(q.bonds);
const hasBond=q=>q.bonds.includes(bond);
const guarded=(q,style)=>q.merge!==false || q.golden!==false || q.price!==0 ||
  style.core.includes(q.name) || style.flex.includes(q.name) ||
  q.bonds.includes(style.main) || hasBond(q);

export function secondMember(style,view,candidates,logits,selected,clock){
  const current=candidates?.[selected]?.act;
  if(style?.id!=='xiexu' || view?.style!==style.id || clock?.phase!=='offer' ||
     current?.kind!=='offer' || !Number.isInteger(selected) ||
     !Array.isArray(view.board) || !Array.isArray(view.hand) || !Array.isArray(view.offer) ||
     !Array.isArray(style.core) || !Array.isArray(style.flex) ||
     clock.pending?.observed!==true || clock.pending.waiting!==false ||
     clock.pending.items!==0 || !Number.isSafeInteger(clock.pending.room) ||
     clock.pending.room<0 || view.hand[clock.pending.room]!==null ||
     ![12,26].includes(clock.reserve) || !Number.isFinite(clock.left) ||
     clock.left<=clock.reserve+5.9 || logits?.length!==candidates.length ||
     !logits.every(Number.isFinite))return selected;
  const owned=[...view.board,...view.hand].filter(q=>q!==null);
  if(!owned.every(validCard))return selected;
  const family=new Set(owned.filter(hasBond).map(p=>p.name));
  if(family.size!==1 || !family.has('角峰'))return selected;
  const seen=new Set();
  let best=-1;
  for(const [i,c] of candidates.entries()){
    const slot=c?.act?.idx;
    if(c?.act?.kind!=='offer'||!Number.isSafeInteger(slot)||slot<0||seen.has(slot))return selected;
    seen.add(slot);
    const q=view.offer[slot];
    if(!validCard(q)||q.price!==0)return selected;
    if(i===selected && (guarded(q,style)||owned.some(p=>p.name===q.name)))return selected;
    if(hasBond(q)&&q.name!=='角峰'&&q.golden===false&&q.merge===false&&
       !owned.some(p=>p.name===q.name)&&(best<0||logits[i]>logits[best]))best=i;
  }
  return best<0 || seen.size!==clock.pending.chess ? selected : best;
}
