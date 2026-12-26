import { computeBonds } from '../.runtime/engine/server/match/bondsMeta.js';

// Only reconsider selling a regular bench operator. An extra copy may be
// expendable, so ask the engine to count distinct members after removal.
export function lostBonds(ps, action, floor) {
  if (action.kind !== 'sell') return [];
  const i = ps.hand.findIndex(p => p?.kind === 'chess' && p.uid === action.uid);
  if (i < 0) return [];
  const atRisk = Object.keys(ps.bonds).filter(id =>
    ps.bonds[id].active && ps.bonds[id].layers >= floor &&
    ps.gd.bond(id)?.countMode === 'BOARD_AND_DECK');
  if (!atRisk.length) return [];
  const hand = ps.hand.slice();
  hand[i] = null;
  const after = computeBonds(ps.gd, {
    board:ps.board, hand, layers:ps.layers, bondCountBonus:ps.bondCountBonus, m:ps.m
  });
  return atRisk.filter(id => !after[id]?.active).map(id => ({
    name:ps.gd.bond(id).name, layers:ps.bonds[id].layers
  }));
}

// Reuse the existing model's scores. The model always offers an end action.
export function reserveChoice(ps, candidates, logits, best, floor, events) {
  const act = candidates[best].act;
  const lost = lostBonds(ps, act, floor);
  if (!lost.length) return best;
  const order = candidates.map((_,i) => i).sort((i,j) => logits[j]-logits[i]);
  const pick = order.find(i => !lostBonds(ps, candidates[i].act, floor).length);
  if (pick === undefined) throw Error('缺少保留手牌的合法动作');
  const card = ps.hand.find(p => p?.uid === act.uid);
  events.push({card:ps.gd.chess(card.id).name, lost, alternative:candidates[pick].act.kind});
  return pick;
}
