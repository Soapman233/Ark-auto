// Offline only. Re-rank after a verified exchange; don't repeat the swap.
const groups=['kjeragShip','siracusaShip'];
const uid=x=>Number.isSafeInteger(x)&&x>0;
const card=p=>uid(p?.uid)&&typeof p.id==='string'&&p.id&&typeof p.name==='string'&&p.name&&
    Array.isArray(p.bonds)&&p.bonds.every(k=>typeof k==='string');
const same=(a,b)=>card(a)&&card(b)&&a.uid===b.uid&&a.id===b.id&&a.name===b.name;
const names=(cards,k)=>new Set(cards.filter(p=>p.bonds.includes(k)).map(p=>p.name));

export function hold(style,roster,cands,scores,i,ctx){
  const q=ctx?.pending,act=cands?.[i]?.act;
  if(!uid(ctx?.round)||ctx.round>10||ctx.phase!=='econ'||ctx.veto!==false||
     style?.id!=='xiexu'||!Array.isArray(style.core)||roster?.style!==style.id||
     !Array.isArray(ctx.history)||!Array.isArray(ctx.disabled)||groups.some(k=>ctx.disabled.includes(k))||
     !Number.isFinite(ctx.left)||!Number.isFinite(ctx.reserve)||ctx.reserve<=0||ctx.left<=ctx.reserve||
     !Array.isArray(cands)||!Number.isSafeInteger(i)||i<0||!uid(act?.uid)||!['bench','sell'].includes(act.kind)||
     !Array.isArray(scores)||scores.length!==cands.length||!scores.every(Number.isFinite)||
     q?.observed!==true||q.waiting!==false||q.proposed!==i||q.veto!==false||q.legalEnd!==true||
     q.queued!==0||q.chess!==0||q.items!==0||
     !Array.isArray(roster.board)||!Array.isArray(roster.hand)||!uid(roster.cap)||
     roster.board.length!==roster.deploy||roster.deploy!==roster.cap)return null;
  const h=ctx.history, pair=h.filter(r=>r?.exchange);
  if(pair.length!==2||h.some(r=>r?.round!==ctx.round))return null;
  const [a,b]=pair, p=a.exchange, f=b.exchange;
  const first=h.indexOf(a);
  if(p.kind!=='bench'||f.kind!=='field'||h[first+1]!==b||a.selected?.kind!=='bench'||
     a.selected.uid!==p.out?.uid||b.selected?.kind!=='field'||b.selected.uid!==p.incoming?.uid||
     !same(p.out,f.out)||!same(p.incoming,f.incoming)||!same(b.roster?.hand?.[p.slot],p.out)||
     p.slot!==f.slot||p.before!==f.before||!Number.isSafeInteger(p.before)||p.before<0||p.before>=6)return null;
  const board=roster.board,pieces=[...board,...roster.hand.filter(p=>p!==null)];
  if(!pieces.every(card)||new Set(pieces.map(p=>p.uid)).size!==pieces.length||
     !board.some(x=>x.uid===act.uid)||groups.some(k=>roster.counts?.[k]!==names(board,k).size))return null;
  const progress=cards=>groups.reduce((s,k)=>{
    const members=names(cards,k), anchor=k===groups[0]?members.has('角峰'):
      style.core.some(name=>name!=='角峰'&&members.has(name));
    return s+Math.min(members.size,anchor?3:2);
  },0);
  const firstPost=h[first+2]?.roster??roster;
  if(!firstPost.board?.some(x=>same(x,p.incoming))||!firstPost.hand?.some(x=>same(x,p.out))||
      progress(firstPost.board)<=p.before||progress(board)<=p.before||
      progress(board.filter(x=>x.uid!==act.uid))>p.before)return null;
  const ends=cands.flatMap((c,k)=>c.act?.kind==='end'?[k]:[]);
  if(ends.length!==1)return null;
  // Preserve all standard candidate and timer filters in the caller. Prefer
  // the highest scored remaining non-removal. Don't loop on freeze or buy back.
  const allowed=new Set(['end','level','equip','refresh']);
  const alt=cands.flatMap((c,k)=>allowed.has(c.act?.kind)?[k]:[])
      .sort((x,y)=>scores[y]-scores[x]||x-y);
  return {index:alt[0],end:ends[0],original:i,target:act.uid,round:ctx.round,
          before:p.before,current:progress(board),origin:p.incoming.uid};
}
