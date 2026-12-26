import { computeBonds } from '../.runtime/engine/server/match/bondsMeta.js';

// A late-game formation change may turn off an already stacked bond.
// Test a single preparation window, including the occasional sale of a
// regular bench member who counts for a BOARD_AND_DECK bond.
export const guardFeatures = [
  'round','hp','funds','freeSlots','activeLayers','kinds50','layersAtRisk',
  'kindsAtRisk','includesDeck','benchAction','onBoard','elite','items',
  'substitutes','alternativeEnds','logitGap'
];

function hypothetical(ps,board,hand) {
  return computeBonds(ps.gd,{board,hand,layers:ps.layers,bondCountBonus:ps.bondCountBonus,m:ps.m});
}

export function removalRisk(ps,act,floor=50) {
  if (act.kind!=='sell' && act.kind!=='bench') return null;
  const loc=ps.find(act.uid);
  if (!loc || loc.piece.kind!=='chess' || !['board','hand'].includes(loc.area)) return null;
  const board=new Map(ps.board), hand=ps.hand.slice();
  if (loc.area==='board') {
    board.delete(loc.key);
    if (act.kind==='bench') {
      const idx=hand.findIndex(x=>!x);
      if(idx<0) return null;
      hand[idx]=loc.piece;
    }
  } else {
    const idx=hand.findIndex(x=>x?.uid===act.uid);
    if (idx<0 || act.kind!=='sell') return null;
    hand[idx]=null;
  }
  const after=hypothetical(ps,board,hand);
  const lost=Object.entries(ps.bonds).filter(([id,b])=>b.active && b.layers>=floor && !after[id]?.active)
    .map(([id,b])=>({id,name:ps.gd.bond(id).name,layers:b.layers,deck:ps.gd.bond(id).countMode==='BOARD_AND_DECK'}));
  return lost.length ? {lost,board,hand,loc} : null;
}

// Count pieces already in the regular hand which can restore every lost
// activation when fielded in the vacated square. No rolls or offers are read.
function substitutes(ps,{lost,board,hand,loc}) {
  if(loc.area!=='board') return 0;
  return hand.filter((p,i)=>{
    if(p?.kind!=='chess' || p.uid===loc.piece.uid) return false;
    const next=hand.slice();
    next[i]=null;
    const state=hypothetical(ps,new Map(board).set(loc.key,p),next);
    return lost.every(b=>state[b.id]?.active);
  }).length;
}

export function guardDecision(round,ps,actions,logits,best,floor=50,protectedIds=null,scope) {
  if (round<13 || round>15 || ps.offers?.length) return null;
  const act=actions[best].act;
  // The original R15 reserve rule is already active on both paths.
  if (scope==='hand' && (round===15 || act.kind!=='sell' ||
      !ps.hand.some(p=>p?.uid===act.uid))) return null;
  const risk=removalRisk(ps,act,floor);
  if(!risk || (protectedIds && !risk.lost.some(b=>protectedIds.includes(b.id)))) return null;
  const order=actions.map((_,i)=>i).sort((a,b)=>logits[b]-logits[a]);
  const alternative=order.find(i=>i!==best && !removalRisk(ps,actions[i].act,floor));
  if(alternative===undefined) return null;
  const {lost,loc}=risk, piece=loc.piece, replacement=actions[alternative].act.kind;
  const x=[round,ps.lp,ps.funds,ps.hand.filter(x=>!x).length,ps.activatedLayers(),
    Object.values(ps.bonds).filter(b=>b.active && b.layers>=floor).length,
    lost.reduce((sum,b)=>sum+b.layers,0),lost.length,Number(lost.some(b=>b.deck)),
    Number(act.kind==='bench'),Number(loc.area==='board'),Number(ps.gd.isGolden(piece.id)),
    piece.items?.length??0,substitutes(ps,risk),Number(replacement==='end'),logits[best]-logits[alternative]];
  if(!x.every(Number.isFinite)) throw Error('无效的转阵特征');
  return {round,x,alternative,original:act.kind,replacement,card:ps.gd.chess(piece.id).name,
    area:loc.area,lost};
}
