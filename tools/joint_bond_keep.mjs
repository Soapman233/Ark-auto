// Offline paired trial. Replace a sale only with a legal end of preparation.
// Evaluate visible board members; a reserve is not an active replacement.
const groups=['kjeragShip','siracusaShip'];
const uid=n=>Number.isSafeInteger(n)&&n>0;
const count=(board,key,skip)=>new Set(board.filter(p=>p.uid!==skip&&p.bonds.includes(key)).map(p=>p.name)).size;
const valid=p=>uid(p?.uid)&&typeof p.name==='string'&&p.name.length>0&&
  Array.isArray(p.bonds)&&p.bonds.every(b=>typeof b==='string');

export function keepBond(view,options,index,ctx){
  const sale=options?.[index]?.act;
  if(view?.style!=='xiexu'||ctx?.phase!=='econ'||!Number.isSafeInteger(index)||index<0||
     sale?.kind!=='sell'||!uid(sale.uid)||!uid(ctx.round)||ctx.round>10||
     !Number.isFinite(ctx.left)||!Number.isFinite(ctx.reserve)||ctx.reserve<=0||ctx.left<=ctx.reserve||
     !Array.isArray(ctx.history)||!Array.isArray(ctx.disabled)||!Array.isArray(options)||
     !Array.isArray(view.board)||!Array.isArray(view.hand)||!Array.isArray(view.active)||
     !uid(view.deploy)||view.deploy!==view.board.length||!uid(view.cap)||view.deploy>view.cap)return null;
  const q=ctx.pending;
  if(q?.observed!==true||q.waiting!==false||q.queued!==0||q.chess!==0||q.items!==0||
     q.veto!==false||q.legalEnd!==true||q.proposed!==index)return null;
  const ends=options.flatMap((o,i)=>o?.act?.kind==='end'?[i]:[]);
  if(ends.length!==1)return null;
  const pieces=[...view.board,...view.hand.filter(p=>p!==null)];
  if(!pieces.every(valid)||new Set(pieces.map(p=>p.uid)).size!==pieces.length)return null;
  const target=view.board.find(p=>p.uid===sale.uid);
  if(!target)return null;
  for(const bond of groups){
    if(!target.bonds.includes(bond)||ctx.disabled.includes(bond)||!view.active.includes(bond)||
       view.counts?.[bond]!==3||count(view.board,bond)!==3||count(view.board,bond,sale.uid)!==2)continue;
    // The contiguous active suffix must originate in this round. No protection
    // carried forward from a former board, previous round or missing observation.
    for(let j=ctx.history.length-1;j>=0;j--){
      const prev=ctx.history[j],r=prev?.roster;
      if(prev?.round!==ctx.round||r?.style!==view.style||!Array.isArray(r.active))break;
      if(r.active.includes(bond))continue;
      if(r.counts?.[bond]===2&&prev.selected?.kind==='field'&&uid(prev.selected.uid)){
        const post=ctx.history[j+1]?.roster??view;
        if(post.counts?.[bond]===3&&post.board?.some(p=>p.uid===prev.selected.uid&&p.bonds?.includes(bond)))
          return {index:ends[0],original:index,target:sale.uid,name:target.name,bond,
                  origin:prev.selected.uid,at:j,round:ctx.round};
      }
      break;
    }
  }
  return null;
}
