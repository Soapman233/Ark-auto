// Offline end-of-prep correction. Leave the engine's formation intact unless
// the exact four-role objective can be reached without displacing bystanders.
import {FIELD,parseKey,pieceDir,tileKey} from '../.runtime/engine/server/match/board.js';
import {arrangeCourt,inspectCourt} from './court-layout.mjs';

const rear='凛御银灰';
const roles=['佩佩',rear,'Mon3tr','阿米娅'];
const complete=p=>p.full&&p.center==='佩佩'&&p.behind===rear;

function preview(ps,center=null){
  const view=Object.create(ps);
  view.board=new Map(ps.board);
  if(center){
    view.board.delete(center.from);
    view.board.set(tileKey(center.row,center.col),center.piece);
  }
  const plan=arrangeCourt(view,false,rear);
  if(!complete(plan))return null;
  // Warfarin can add coverage but is not part of this objective.
  const moves=plan.moves.filter(m=>roles.includes(m.name));
  if(center){
    const {row,col,piece}=center;
    const rotate=moves.find(m=>m.uid===piece.uid);
    if(rotate)moves.splice(moves.indexOf(rotate),1);
    moves.unshift({uid:piece.uid,row,col,dir:rotate?.dir??pieceDir(piece)});
  }
  if(!moves.length||moves.length>5)return null;

  // Recheck the actual order, including newly vacated tiles. The reporting
  // path uses inspectCourt without a preferred rear, important with duplicates.
  view.board=new Map(ps.board);
  for(const {uid,row,col,dir} of moves){
    const [from,piece]=[...view.board].find(([,p])=>p.uid===uid);
    const key=tileKey(row,col);
    if((key!==from&&view.board.has(key))||!view._legal(piece,row,col))return null;
    view.board.delete(from);
    view.board.set(key,{...piece,dir});
  }
  return complete(inspectCourt(view))?moves:null;
}

// The regular planner turns Pepe in place. If her tile lacks the required
// neighbours, try the nearest legal empty centre. A deployed summon pins its
// owner, so prefer relocating Pepe adjacent to Mon3tr over moving her summon.
function relocate(ps){
  const view=Object.create(ps),owners=new Set(),places=[];
  for(const p of ps.board.values())if(p.kind==='token')owners.add(p.ownerUid);
  for(const [from,piece] of ps.board){
    if(piece.kind!=='chess'||ps.gd.chess(piece.id).name!=='佩佩'||owners.has(piece.uid))continue;
    const [r,c]=parseKey(from);
    if(!view._legal(piece,r,c))continue;
    for(let row=FIELD.r0;row<=FIELD.r1;row++)for(let col=FIELD.c0;col<=FIELD.c1;col++){
      if(ps.board.has(tileKey(row,col))||!view._legal(piece,row,col))continue;
      places.push({row,col,from,piece,distance:Math.abs(row-r)+Math.abs(col-c)});
    }
  }
  for(const center of places.sort((a,b)=>a.distance-b.distance)){
    const moves=preview(ps,center);
    if(moves)return moves;
  }
  return null;
}

export function finishCourt(ps){
  if(ps._gate?.()||!ps.bonds.skillfulShip?.active)return 0;
  const names=new Set([...ps.board.values()].filter(p=>p.kind==='chess').map(p=>ps.gd.chess(p.id).name));
  if(!roles.every(n=>names.has(n))||complete(inspectCourt(ps)))return 0;
  const moves=preview(ps)??relocate(ps);
  if(!moves)return 0;
  for(const {uid,row,col,dir} of moves){
    const result=ps.move(uid,{area:'board',row,col},dir);
    const placed=ps.board.get(tileKey(row,col));
    if(!result?.ok||placed?.uid!==uid||pieceDir(placed)!==dir)
      throw Error('四合院站位回执异常 '+uid);
  }
  if(!complete(inspectCourt(ps))||!ps.bonds.skillfulShip?.active)throw Error('四合院站位与预演不符');
  return moves.length;
}
