import {FIELD} from '../.runtime/engine/server/match/board.js';

// Record the observable pre-action roster. Never feed command metadata back
// into the ranker. Economic field actions without a tile need an empty one.
export function commandPair(ps,q,base={kind:'end'},candidate){
  const ids=a=>a.map(p=>p?.uid??null);
  const board=[...ps.board].map(([k,p])=>{
    const [row,col]=k.split(',').map(Number);
    return {uid:p.uid,row,col,dir:p.dir||'RIGHT'};
  });
  const pieces=[...ps.hand,...ps.board.values()].filter(Boolean).map(p=>{
    const r=p.kind==='chess'&&ps.gd.chess(p.id);
    const resolved=r?.diyFor||r?.isDiy?{name:r.name,position:r.position,
      placeOnRanged:r.placeOnRanged===true,rangedTilesOnly:r.rangedTilesOnly===true}:undefined;
    return {uid:p.uid,id:p.id,kind:p.kind,owner:p.ownerUid,resolved};
  });
  const own={hand:ids(ps.hand),temp:ids(ps.temp),board,pieces,
    tiles:Object.fromEntries(ps.deployMap()),cap:ps.deployCap};
  const resolve=a=>{
    if(a.kind!=='field'||a.to)return a;
    const piece=ps.find(a.uid)?.piece;
    if(piece)for(let row=FIELD.r0;row<=FIELD.r1;row++)for(let col=FIELD.c0;col<=FIELD.c1;col++)
      if(!ps.board.has(row+','+col)&&ps._legal(piece,row,col))
        return {...a,to:{area:'board',row,col}};
    return a;
  };
  const {kind,uid,out,free,row,col,dir}=q;
  return {base:resolve(base),candidate:resolve(candidate??{kind,uid,out,free,row,col,dir}),own};
}
