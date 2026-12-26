// Offline only. Prefer missing names at sequential rewards. No paid buys;
// do not clear slots for a partial quartet.
const rank=['佩佩','凛御银灰','Mon3tr','阿米娅'];
const urgent=a=>['sell','bench'].includes(a.kind);
function afterDrop(ps,p,q){
  const view=Object.create(ps);
  view.board=new Map(ps.board);
  if(!view.board.delete(ps.find(q.uid).key))return false;
  for(let row=9;row<=12;row++)for(let col=2;col<=10;col++){
    if(!view.board.has(row+','+col)&&view._legal(p,row,col))return true;
  }
  return false;
}
export function pick({ps,round,left,reserve,stop,sold,benched,list,index,offer,board,hand,held,original,name,core,memory:m}){
  if(round!==m.round){
    if(m.pending)throw Error('Swap missing before next round');
    m.round=round;m.changes=0;
  }
  const same=n=>held.filter(v=>v===n).length;
  const acquired=rank.filter(n=>same(n)).length, on=board.map(name);
  const full=ps.deployCount===ps.deployCap, room=ps.hand.includes(null);
  const free=left-reserve;
  const select=(row,reason)=>{
    if(row.k===index)return null;
    m.changes++;
    return {index:row.k,reason};
  };
  if(m.pending){
    const field=list.find(x=>x.a.kind==='field'&&x.n===m.pending);
    if(!field||stop!==null||offer||full||free<7)throw Error('Incomplete paired swap');
    m.pending=null;
    return select(field,'deploy');
  }
  if(stop!==null||round<7||ps.lp<8||!ps.deployCount||m.changes>=10||free<7||!ps.tempEmpty)return;
  const a=original.a;
  if(offer){
    if(!room||round>14||free<27||!original.n||core(original.n)&&!same(original.n)||
        ps.completesChessMerge(original.p.id))return;
    const q=list.filter(x=>x.a.kind==='offer'&&core(x.n)&&!same(x.n)&&!x.p.sold&&!sold.has(ps.gd.baseIdOf(x.p.id)))
      .sort((x,y)=>rank.indexOf(x.n)-rank.indexOf(y.n))[0];
    if(q)return select(q,'reward');
    return;
  }
  if(ps.offers?.length)return;
  const protect=urgent(a)&&core(original.n)&&same(original.n)===1;
  const complete=acquired===4;
  if(complete){
    const need=hand.filter(p=>core(name(p))&&!on.includes(name(p))&&!benched.includes(p.uid))
      .sort((x,y)=>rank.indexOf(name(x))-rank.indexOf(name(y)));
    for(const p of need){
      const field=list.find(x=>x.a.kind==='field'&&x.p===p);
      if(field)return select(field,'deploy');
      if(!full||free<24||!room||same(name(p))>1)continue;
      const owners=new Set([...ps.board.values()].filter(u=>u.kind==='token').map(u=>u.ownerUid));
      const candidates=list.filter(x=>{
        const q=x.p;
        if(x.a.kind!=='bench'||!x.n||core(x.n)||q.items?.length||owners.has(q.uid)||ps.gd.isGolden(q.id))return false;
        if(ps.gd.chess(q.id).bonds.some(id=>!ps.gd.chess(p.id).bonds.includes(id)&&ps.bonds[id]?.active&&
            ps.bonds[id].layers>=100&&ps.gd.bond(id).thresholds.includes(ps.bonds[id].count)))return false;
        return afterDrop(ps,p,q);
      }).sort((x,y)=>y.logit-x.logit);
      if(candidates.length){
        m.pending=name(p);
        return select(candidates[0],'clear');
      }
    }
  }
  if(!protect)return;
  const end=list.find(x=>x.a.kind==='end');
  if(full&&end&&(complete||free<=21||ps.funds<3))return select(end,'retain');
  const allowed=list.filter(({a:b,p,n})=>{
    if(['field','level','equip'].includes(b.kind))return true;
    if(b.kind==='refresh')return !ps.shop.frozen&&ps.shop.freeRefreshes>0;
    if(b.kind==='buy')return room&&free>=12.1&&n&&!sold.has(ps.gd.baseIdOf(p.id))&&ps.completesChessMerge(p.id);
    return false;
  }).sort((x,y)=>y.logit-x.logit);
  if(allowed.length)return select(allowed[0],'keep');
  if(full&&end)return select(end,'retain');
}
export function layout({ps,left,reserve,plan,arrangeCourt,memory}){
  if(memory.pending)throw Error('Pending swap');
  if(ps._gate?.())return [];
  if(!ps.bonds.skillfulShip?.active||!plan?.full||plan.behind!=='凛御银灰'||!plan.moves.length||left-reserve<plan.moves.length*3.5)return [];
  return arrangeCourt(ps,true,'凛御银灰').moves;
}
