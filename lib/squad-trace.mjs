// A second pass can only annotate an existing roster. No action changes.
import {create as frozen} from './squad-plan.mjs';
export function create(...args){
  const control=frozen(...args);
  let scanned=false;
  function observed(which){
    return function(m,ps,...tail){
      const result=control[which](m,ps,...tail);
      if(!scanned){
        const first=control.metrics().first;
        if(first){
          scanned=true;
          for(const p of first.command.own.pieces){
            if(p.kind!=='chess')continue;
            const rec=ps.gd.chess(p.id);
            if(rec?.isDiy||rec?.diyFor)p.resolved={name:rec.name,position:rec.position,
              placeOnRanged:rec.placeOnRanged===true,rangedTilesOnly:rec.rangedTilesOnly===true};
          }
        }
      }
      return result;
    };
  }
  return {...control,pick:observed('pick'),layout:observed('layout')};
}
