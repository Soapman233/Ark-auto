// Offline paired study. Only the very next projected action may change.
// Match the awarded card by slot and ID before requesting its legal field move.
const bond='kjeragShip';
const member=p=>Array.isArray(p?.bonds)&&p.bonds.includes(bond);
const free=p=>member(p)&&p.golden===false&&p.merge===false&&p.price===0;
export function rewardField(previous,view,candidates,normal,clock){
  if(previous?.phase!=='offer'||previous.round!==clock?.round||
    !Number.isSafeInteger(clock.round)||clock.round<1||clock.phase!=='econ'||
    previous.normal===previous.alternate||previous.selectedIndex!==previous.alternate||
    previous.selected?.kind!=='offer'||previous.pending?.queued!==0||
    previous.pending?.observed!==true||previous.pending.waiting!==false||
    previous.pending.items!==0||previous.roster?.style!=='xiexu'||view?.style!=='xiexu'||
    clock.pending?.observed!==true||clock.pending.waiting!==false||clock.pending.veto!==false||
    clock.pending.queued!==0||clock.pending.chess!==0||clock.pending.items!==0||
    ![12,26].includes(clock.reserve)||!Number.isFinite(clock.left)||
    clock.left<=clock.reserve+7||clock.veto!==false||
    !Number.isSafeInteger(view.deploy)||view.deploy<1||
    !Number.isSafeInteger(view.cap)||view.cap<=view.deploy||
    !Array.isArray(view.board)||!Array.isArray(view.hand)||!Array.isArray(candidates)||
    !Number.isSafeInteger(normal)||!['buy','refresh','field','sell','level'].includes(candidates[normal]?.act?.kind))
    return normal;
  const idx=previous.selected.idx,slot=previous.pending.room;
  if(!Number.isSafeInteger(idx)||idx<0||!Number.isSafeInteger(slot)||slot<0||
    previous.roster.hand?.[slot]!==null)return normal;
  const offer=previous.roster.offer?.[idx],card=view.hand[slot];
  if(!free(offer)||!free(card)||!Number.isSafeInteger(card.uid)||card.uid<=0||
    typeof card.id!=='string'||!card.id||card.id!==offer.id||typeof card.name!=='string'||
    !card.name||card.name!==offer.name||card.name==='角峰'||
    !view.board.some(p=>p?.name==='角峰'&&member(p))||
    [...view.board,...view.hand].some(p=>p!==null&&p!==card&&
      (!p||p.name===card.name||p.uid===card.uid||(member(p)&&p.name!=='角峰'))))return normal;
  const fields=candidates.filter(c=>c?.act?.kind==='field'&&c.act.uid===card.uid);
  if(fields.length!==1)return normal;
  const tile=fields[0].act.to;
  if(tile?.area!=='board'||![tile.row,tile.col].every(n=>Number.isSafeInteger(n)&&n>=0))return normal;
  return candidates.indexOf(fields[0]);
}
