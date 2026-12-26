// Test local moves after regular placement in the last two rounds.
// The rear operator might have been sold. Log only executed moves.
import {own,name,move} from './silver-line.mjs';
import {frontOf} from '../.runtime/engine/server/sim/dir.js';

export function pairAtBoss(ps,rec,{pair:[r,c,dir],helper,solo}){
  const place=(unit,row,col,d)=>{
    const p=own(ps).find(q=>name(ps,q)===unit);
    if(!p||!ps._legal(p,row,col))return false;
    const key=row+','+col;
    if(ps.board.get(key)===p&&p.dir!==d&&!ps._roomForOutOfRange(p,key,d))return false;
    move(ps,p,key,d,rec.moves);
    return true;
  };
  if(!place('佩佩',r,c,dir)||solo)return;
  const [y,x]=frontOf(r,c,dir,-1);
  if(!place('凛御银灰',y,x,dir))return;
  if(helper)place('阿米娅',r,c+1,'LEFT');
}
