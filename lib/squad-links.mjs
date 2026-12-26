import {pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {frontOf,DIRS} from '../.runtime/engine/server/sim/dir.js';

const chess=p=>p?.kind==='chess';
const unit=(ps,p)=>chess(p)?ps.gd.chess(p.id).name:null;
const bonds=(ps,p)=>chess(p)?pieceBonds(ps.gd,p,ps.m.rules):[];
export const draggable=(r,c)=>r>=9&&r<=12&&c>=3&&c<=9;

// Prefer staying on the model's tile. Move at most one support into a free
// calibrated square. Never evict a unit or break another high-layer link.
export function supply(s,ps,r,used){
  const options=[],court=s.id==='court';
  const owners=new Set([...ps.hand,...ps.board.values()].filter(p=>p?.kind==='token').map(p=>p.ownerUid));
  const supported=p=>bonds(ps,p).filter(id=>ps.bonds[id]?.active&&!ps.gd.bond(id).noStack);
  const board=[...ps.board].filter(([,p])=>chess(p)).map(([k,p])=>{
    const [row,col]=k.split(',').map(Number);
    return {k,p,n:unit(ps,p),row,col};
  });
  if(board.some(b=>!draggable(b.row,b.col)))return;
  for(const {k,p,n,row,col} of board){
    if(owners.has(p.uid)||used.has(p.uid)||!['帕拉斯','空弦','佩佩','阿米娅','凛御银灰'].includes(n))continue;
    if(n==='凛御银灰'&&!court||n!=='帕拉斯'&&r>=14)continue;
    const sign=n==='佩佩'?-1:1;
    const links=({p:t,n:name})=>p!==t&&bonds(ps,t).includes(s.main)&&
      (!['阿米娅','凛御银灰'].includes(n)||['佩佩','纯烬艾雅法拉','黑键','云迹'].includes(name));
    const allies=board.filter(links);
    const key=frontOf(row,col,p.dir||'RIGHT',sign).join(',');
    if(allies.some(b=>b.k===key))continue;
    // Keep every existing stackable recipient bond, even below 160 layers.
    // Several weaker bonds can all benefit from one direction at once.
    const retained=supported(ps.board.get(key));
    for(const b of allies)for(const dir of DIRS){
      if(!retained.every(id=>bonds(ps,b.p).includes(id)))continue;
      const [y,x]=frontOf(b.row,b.col,dir,-sign);
      const move=k!==y+','+x,d=Math.abs(y-row)+Math.abs(x-col);
      if(!draggable(y,x)||!ps._legal(p,y,x))continue;
      if(move&&(ps.board.has(y+','+x)||!court||r>=14||ps.lp<14||d>3||
        !['帕拉斯','阿米娅','凛御银灰'].includes(n)))continue;
      const boost=+(b.n==='佩佩'&&['阿米娅','凛御银灰'].includes(n));
      const value=({帕拉斯:9,佩佩:8,阿米娅:6,凛御银灰:4,空弦:3})[n]+boost*4;
      options.push({kind:'aim',n,uid:p.uid,row:y,col:x,dir,move,recipient:b.p.uid,
        priority:value-d-(move?2:0)+Number(p.dir===dir)+supported(b.p).length});
    }
  }
  return options.sort((a,b)=>b.priority-a.priority)[0];
}
