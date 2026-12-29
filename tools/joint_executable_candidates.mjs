// Offline only. Preserve enumerate's order and feature vectors. The executable
// bridge source and the guard below are hashed in the comparison manifest.
import {selectExecutable} from './desktop_candidates.mjs';

export function projected(ps,phase,candidates,C){
  const {shop,temp}=ps.privateView(),removed=[],legal=[];
  const tiles=[...ps.deployMap().keys()];
  for(const c of candidates){
    const a=c.act;
    let reason;
    switch(a.kind){
      case 'link':case 'skipOffer':reason=a.kind;break;
      case 'buy':{
        const price=shop?.slots?.[a.idx]?.price;
        if(!ps.shop?.slots?.[a.idx]||!Number.isInteger(price)||price<0)reason='price';
        break;
      }
      case 'level':if(!Number.isFinite(shop?.upgradePrice))reason='upgradePrice';break;
      case 'sell':{
        const loc=ps.find(a.uid);
        if(loc?.piece?.kind!=='chess'||!['hand','board'].includes(loc.area))reason='sellLocation';
        break;
      }
      case 'field':{
        const piece=ps.find(a.uid)?.piece;
        let dest;
        if(piece)for(const key of tiles){
          const [row,col]=key.split(',').map(Number);
          if(!ps.board.has(key)&&ps._legal(piece,row,col)){
            dest={area:'board',row,col};break;
          }
        }
        if(!dest)reason='tile';else a.to=dest;
        break;
      }
      case 'bench':{
        const idx=C.freeHandIdx(ps);
        if(!Number.isInteger(idx)||idx<0)reason='hand';
        else a.to={area:'hand',idx};
        break;
      }
      case 'offer':case 'refresh':case 'freeze':case 'equip':case 'end':break;
      default:throw Error('Unverified action '+a.kind);
    }
    if(reason)removed.push({a,reason});else legal.push(c);
  }
  return {phase,legal,removed,temp};
}

export function rerank(panel,scores,best){
  if(!panel.legal.length)throw Error('No legal candidates');
  if(panel.phase!=='econ')return null;
  return selectExecutable(panel.legal,scores,best,uid=>{
    const held=panel.temp?.slice(0,5).filter(p=>p?.uid===uid&&p.kind==='item');
    if(held?.length!==1||!held[0].id)throw Error('Ambiguous equipment UID');
    return held[0].id;
  });
}

export function applyProjected(m,ps,c,C){
  const a=c.act;
  if(a.kind==='field')return C.okR(ps.move(a.uid,a.to,'RIGHT'));
  if(a.kind==='bench')return C.okR(ps.move(a.uid,a.to));
  return C.apply(m,ps,c);
}
