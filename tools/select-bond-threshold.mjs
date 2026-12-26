// One branching action per opening lets us score all predeclared cutoffs
// using the same two complete rollouts, including post-action RNG changes.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { goalStats } from '../lib/bond-goal.mjs';
import { readBranches, shouldChange } from '../lib/bond-evaluation.mjs';

const [input,dir,output] = process.argv.slice(2);
if (!input || !dir || !output || resolve(input) === resolve(output)) {
  throw Error('请提供原始权重、独立选型目录和新的权重路径');
}
const model = JSON.parse(readFileSync(input,'utf8'));
assert.ok(!model.selection,'模型已选型');
const {cfg:{seeds,goal},pairs}=readBranches(dir,model);
const baseline = goalStats(pairs.map(p=>p.baseline),goal);
const candidates = [0,0.1,0.25].map(threshold => {
  const changes = pairs.filter(p=>shouldChange(p,threshold)).length;
  const stats = goalStats(pairs.map(p=>shouldChange(p,threshold) ? p.alternative : p.baseline),goal);
  return {threshold,changes,...stats};
});
const eligible = candidates.filter(c=>c.changes && c.wins>=baseline.wins && c.hidden>=baseline.hidden);
const best = eligible.sort((a,b)=>b.joint-a.joint || b.thousand-a.thousand ||
  b.medianTotal-a.medianTotal || b.threshold-a.threshold)[0];
// In the absence of a safe choice, evaluate only the strictest setting
// as a diagnostic. No candidate is promoted by this script.
model.selection = {seeds,baseline,candidates,threshold:best?.threshold ?? 0.25,
  improved:!!best && best.joint>baseline.joint};
writeFileSync(output,JSON.stringify(model,null,2));
console.table([baseline,...candidates]);
console.log('固定阈值',model.selection.threshold,'选型集联合达标改善',model.selection.improved);
