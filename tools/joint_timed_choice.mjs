// Counterfactual cold-clock study only. Never modify the game or debit a
// projected reward before it appears. Keep mandatory offers executable.
import {jointBudget} from './joint_cold_budget.mjs';

export function applyQuote(ps, candidates, index, boss, time, disabled){
  const action = candidates[index].act;
  if (!['buy','sell','equip'].includes(action.kind)) return {index, quote:null};
  const end = candidates.findIndex(c => c.act.kind === 'end');
  const quote = jointBudget(ps, action, boss, disabled);
  if (!Number.isFinite(quote.seconds) || !Number.isFinite(time)) throw Error('Missing clock or quote');
  const legalEnd = end >= 0 && ps.deployCount > 0;
  const veto = legalEnd && time <= quote.seconds;
  return {index:veto ? end : index, quote:{...quote, proposed:index, legalEnd, veto}};
}
