// Exactly one intervention per opening. Every input must be available before
// the selected action. No seed, future shop roll or combat RNG enters the net.
export const tempoFeatures = [
  'round','lp','fundsAfterLevel','levelCost','freeSlots','pairs','elite',
  'layers','activeStackable','modelLevels','isRefresh','isMerge','matchingCopies',
  'actionCost','logitGap','firstPromotionAvailable'
];

export function acceptTempo(decision, score, threshold, mergeOnly = false) {
  return score > threshold && (!mergeOnly ||
    (decision.original === 'level' && decision.replacement === 'buy' && decision.merge === true));
}

export function tempoDecision(round, ps, candidates, logits, best) {
  if (round < 5 || round > 8 || ps.shop.level !== 3 || ps.offers?.length) return null;
  const level = candidates.findIndex(c => c.act.kind === 'level');
  if (level < 0) return null;
  const options = [];
  for (const [i,{act}] of candidates.entries()) {
    const s = act.kind === 'buy' ? ps.shop.slots[act.idx] : null;
    if (s?.kind === 'chess' && !s.sold) {
      options.push({i, card:ps.gd.chess(s.id).name, merge:ps.completesChessMerge(s.id),
        copies:ps.countCopies(ps.gd.baseIdOf(s.id)), cost:ps.priceOf(s)});
    } else if (act.kind === 'refresh') {
      options.push({i,card:null,merge:false,copies:0,
        cost:ps.shop.freeRefreshes>0 ? 0 : ps.shop.refreshPrice ?? 1});
    }
  }
  // If the original policy wants to upgrade, contrast with an immediate
  // promotion where available, otherwise its highest-ranked buy or reroll.
  const other = best === level
    ? options.sort((a,b)=>Number(b.merge)-Number(a.merge)||logits[b.i]-logits[a.i])[0]
    : options.find(x=>x.i===best);
  if (!other) return null;
  const alternative = best===level ? other.i : level;
  const owned = ps.allChess(), gd = ps.gd;
  const elite = owned.filter(p=>gd.isGolden(p.id)).length;
  const pairs = new Set(owned.filter(p=>ps.completesChessMerge(p.id)).map(p=>gd.baseIdOf(p.id))).size;
  const active = Object.entries(ps.bonds).filter(([id,b])=>b.active && !gd.bond(id).noStack).length;
  const cost = Math.max(0,ps.shop.upgradePrice);
  const x = [round,ps.lp,ps.funds-cost,cost,ps.hand.filter(p=>!p).length,pairs,elite,
    ps.activatedLayers(),active,Number(best===level),Number(!other.card),Number(other.merge),
    other.copies,other.cost,logits[best]-logits[alternative],
    Number(ps.bandId==='band_bonus' && !ps.round['command:promote'])];
  if (!x.every(Number.isFinite)) throw Error('无效的运营特征');
  return {round,x,alternative,original:candidates[best].act.kind,
    replacement:candidates[alternative].act.kind,card:other.card,merge:other.merge};
}
