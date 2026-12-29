// Seat-local observation before dispatch. Exclude other seats and future rewards.
import {required} from './desktop_alliance.mjs';
import {formation} from './desktop_squad_rules.mjs';
import {inspectCourt} from '../lib/court-layout.mjs';

export function observeFormation(style, ps){
  const bonds = [...new Set([...required(style),...style.support])];
  const card = (p,area)=>{
    if(p?.kind!=='chess'||p.sold)return null;
    const info=ps.gd.chess(p.id);
    const offer=area==='offer',shop=area==='shop';
    return {
      id:p.id,name:info.name,uid:shop||offer?null:p.uid,golden:ps.gd.isGolden(p.id),
      bonds:info.bonds.filter(k=>bonds.includes(k)),tier:info.tier,
      price:shop?ps.priceOf(p):0,merge:(offer||shop)&&ps.completesChessMerge(p.id),
    };
  };
  const area=(cards,name)=>Array.from(cards,p=>card(p,name));
  const board=area(ps.board.values(),'board').filter(Boolean);
  const hand=area(ps.hand,'hand');
  return {
    style:style.id,level:ps.shop.level,lp:ps.lp,funds:ps.funds,cap:ps.deployCap,deploy:ps.deployCount,
    board,hand,shop:area(ps.shop.slots,'shop'),offer:area(ps.offers?.[0]?.slots??[],'offer'),
    active:bonds.filter(k=>ps.bonds[k]?.active===true),
    counts:Object.fromEntries(bonds.map(k=>[k,ps.bonds[k]?.count??0])),
    formed:formation(style,ps,style.id==='court'?inspectCourt(ps):null),
  };
}
