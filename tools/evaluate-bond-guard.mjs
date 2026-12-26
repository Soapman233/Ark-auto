// Score the already frozen policy on a disjoint, complete set of paired
// continuations. Never fit a threshold or skip a loss in this command.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {goalStats,kindCount} from '../lib/bond-goal.mjs';
import {readBranches,shouldChange} from '../lib/bond-evaluation.mjs';

const [path,dir]=process.argv.slice(2);
if(!path || !dir) throw Error('请选择已固定阈值的转阵模型和独立对照目录');
const model=JSON.parse(readFileSync(path,'utf8'));
const threshold=model.selection?.threshold;
assert.ok(Number.isFinite(threshold),'请先固定阈值');
assert.ok(!model.selection.scope,'限定动作范围后需重新模拟，不能复用原转阵轨迹');
const {cfg,pairs}=readBranches(dir,model);
assert.ok(cfg.parent,'只支持转阵决策');
const {goal}=cfg;
const selected=p=>shouldChange(p,threshold) ? p.alternative : p.baseline;
const baseline=pairs.map(p=>p.baseline);
const always=pairs.map(p=>p.alternative);
const learned=pairs.map(selected);
const joint=r=>Number(r.win && r.total>=goal.total && kindCount(r,goal.floor)>=goal.kinds);
const describe=rows=>({
  ...goalStats(rows,goal),six:goalStats(rows,{...goal,kinds:6}).joint,
  gained:rows.filter((r,i)=>joint(r) && !joint(baseline[i])).length,
  lost:rows.filter((r,i)=>!joint(r) && joint(baseline[i])).length
});
const summary={
  rule:cfg.rule,goal,threshold,seeds:cfg.seeds,
  decisions:pairs.filter(p=>p.decision).length,
  changes:pairs.filter(p=>shouldChange(p,threshold)).length,
  simulations:pairs.length+pairs.filter(p=>!p.reused).length,
  baseline:describe(baseline),always:describe(always),learned:describe(learned)
};
const csv=[['种子','回合','原动作','干员','区域','预计失效的盟约','替补数','模型预测收益差','模型选择保护',
  ...['基线','全部保护','模型选择'].flatMap(k=>['主线','隐藏','总层','种数','联合达标'].map(t=>k+t))]];
const result=r=>[+r.win,+r.hiddenCleared,r.total,kindCount(r,goal.floor),joint(r)];
for(const p of pairs){
  const d=p.decision;
  csv.push([p.seed,d?.round,d?.original,d?.card,d?.area,d?.lost.map(b=>b.name+b.layers).join('、'),
    d?.x[cfg.features.indexOf('substitutes')],p.score,+shouldChange(p,threshold),
    ...result(p.baseline),...result(p.alternative),...result(selected(p))]);
}
const quote=v=>typeof v==='string' ? '"'+v.replaceAll('"','""')+'"' : v;
writeFileSync(join(dir,'evaluation.csv'),'\uFEFF'+csv.map(r=>r.map(quote).join(',')).join('\r\n')+'\r\n');
writeFileSync(join(dir,'evaluation.json'),JSON.stringify({...summary,model},null,2));
console.log('可保护开局',summary.decisions,'模型实际保护',summary.changes,'模拟次数',summary.simulations);
console.table({baseline:summary.baseline,always:summary.always,learned:summary.learned});
