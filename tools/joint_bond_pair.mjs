// Research only, on the acting player's projected candidates. A newly bought
// card is never assumed to be on the board. Re-evaluate from the next hand.
const groups=['kjeragShip','siracusaShip'];
const nameSet=(cards,bond)=>new Set(cards.filter(p=>p.bonds.includes(bond)).map(p=>p.name));
const known=p=>p && typeof p.name==='string' && p.name && typeof p.id==='string' && p.id &&
  Array.isArray(p.bonds) && typeof p.golden==='boolean' && typeof p.merge==='boolean';
const positive=n=>Number.isSafeInteger(n)&&n>0;
const tile=q=>q?.area==='board'&&[q.row,q.col].every(n=>Number.isSafeInteger(n)&&n>=0);
const empty=q=>q?.observed===true&&q.waiting===false&&q.queued===0&&
  q.chess===0&&q.items===0&&q.veto===false&&q.legalEnd===true;

export function fillBond(style,view,options,scores,original,ctx){
  const current=options?.[original]?.act;
  if(style?.id!=='xiexu'||view?.style!=='xiexu'||!Array.isArray(style.core)||
    ctx?.phase!=='econ'||ctx.veto!==false||!empty(ctx.pending)||!positive(ctx.round)||
    ctx.round>10||!positive(view.level)||view.level>4||!positive(view.deploy)||
    !positive(view.cap)||view.deploy>=view.cap||!Array.isArray(view.board)||
    !Array.isArray(view.hand)||!Array.isArray(view.shop)||!Array.isArray(view.active)||
    !Array.isArray(view.offer)||view.offer.length||view.formed!==false||
    !Array.isArray(options)||!Number.isSafeInteger(original)||
    !['field','refresh','buy','sell'].includes(current?.kind)||
    !Number.isFinite(ctx.left)||ctx.reserve!==12||ctx.left<=ctx.reserve+7||
    !Array.isArray(ctx.history)||!Array.isArray(ctx.disabled)||!Array.isArray(ctx.sold)||
    !scores||scores.length!==options.length||!scores.every(Number.isFinite))return null;
  const hand=view.hand.filter(p=>p!==null),board=view.board;
  const held=[...board,...hand];
  if(!held.every(p=>known(p)&&positive(p.uid))||new Set(held.map(p=>p.uid)).size!==held.length)
    return null;
  const cards=new Map(hand.map(p=>[p.uid,p]));
  const purchases=ctx.history.filter(r=>r.round===ctx.round&&r.bondAction?.kind==='buy');
  const moved=new Set(ctx.history.filter(r=>r.round===ctx.round&&['field','bench'].includes(r.selected?.kind))
    .map(r=>r.selected.uid));
  const protectedPick=p=>!known(p)||p.merge||p.golden||style.core.includes(p.name)||
    groups.some(b=>p.bonds.includes(b))||held.some(q=>q.name===p.name&&q.uid!==p.uid);
  if(current.kind==='buy'&&protectedPick(view.shop[current.idx]))return null;
  if(current.kind==='field'&&protectedPick(cards.get(current.uid)))return null;
  const free=view.cap-view.deploy, candidates=[];
  for(const bond of groups){
    if(view.active.includes(bond)||ctx.disabled.includes(bond))continue;
    const on=nameSet(board,bond), owned=nameSet(held,bond);
    if(on.size>=3||view.counts?.[bond]!==on.size)continue;
    const core=n=>bond==='kjeragShip'?n==='角峰':style.core.includes(n)&&n!=='角峰';
    const anchored=[...owned].some(core);
    for(const [index,c] of options.entries()){
      const act=c?.act;
      if(index===original||!['buy','field'].includes(act?.kind))continue;
      const buying=act.kind==='buy';
      const p=buying?view.shop[act.idx]:cards.get(act.uid);
      if(!known(p)||!p.bonds.includes(bond)||on.has(p.name)||(!anchored&&!core(p.name)))continue;
      if(buying){
        const slot=ctx.pending.room;
        if(current.kind==='sell'||current.kind==='field'||p.golden||p.merge||owned.size>=3||
          owned.has(p.name)||held.some(q=>q.name===p.name)||ctx.sold.includes(p.name)||
          !Number.isSafeInteger(act.idx)||act.idx<0||!Number.isSafeInteger(slot)||slot<0||
          view.hand[slot]!==null||!positive(view.funds)||!positive(p.price)||p.price>view.funds||
          purchases.length>=2||free<owned.size-on.size+1||
          ctx.left<=ctx.reserve+12.1+7+3.5*(owned.size-on.size))continue;
      }else{
        if(!tile(act.to)||moved.has(p.uid)||options.filter(o=>o?.act?.kind==='field'&&o.act.uid===p.uid).length!==1||
          (current.kind==='sell'&&current.uid!==p.uid))continue;
      }
      // Capture a third distinct member before spending on a new pair.
      // The model breaks ties within an equivalent tier of the same action.
      const rank=(buying?0:16)+(buying?owned.size:on.size)*4+Number(core(p.name));
      candidates.push({kind:act.kind,index,bond,id:p.id,name:p.name,rank,held:owned.size,
        on:on.size,uid:buying?null:p.uid,price:buying?p.price:0,score:scores[index]});
    }
  }
  return candidates.sort((a,b)=>b.rank-a.rank||b.score-a.score||a.index-b.index)[0]??null;
}
